import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import os
from pathlib import Path
import shutil
import ssl
import stat
import struct
import subprocess
import tempfile
import threading
import unittest
import warnings
import zipfile
from unittest.mock import patch
from dmr_dashboard import update_bundle as bundle

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Linux OpenSSL Ed25519 bundles')
class UpdateBundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys=tempfile.TemporaryDirectory();root=Path(cls.keys.name)
        for name in ('release','other'):
            private=root/(name+'.pem');public=root/(name+'.der')
            subprocess.run(['/usr/bin/openssl','genpkey','-algorithm','ED25519','-out',str(private)],check=True,capture_output=True,timeout=10)
            private.chmod(0o600)
            subprocess.run(['/usr/bin/openssl','pkey','-in',str(private),'-pubout','-outform','DER','-out',str(public)],check=True,capture_output=True,timeout=10)
        cls.private=root/'release.pem';cls.public=root/'release.der';cls.other=root/'other.der'
        subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(root/'tls.pem'),'-out',str(root/'tls.crt'),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost'],check=True,capture_output=True,timeout=15)

    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.version='0.1.0-preview.999-dev'
        self.app=self.root/'source/dmr_dashboard';self.app.mkdir(parents=True)
        (self.app/'__init__.py').write_text('__version__ = "'+self.version+'"\n')
        (self.app/'server.py').write_text('# SYNTHETIC SERVER\n')
        (self.app/'control.py').write_text('# SYNTHETIC CONTROL\n')
        (self.app/'static/subdir').mkdir(parents=True)
        (self.app/'static/subdir/public.js').write_text('// PUBLIC TEST ASSET\n')
        self.package=self.root/'application.zip'
        bundle.build_bundle(self.app,self.private,self.package,self.version,17)
    def tearDown(self):self.temp.cleanup()
    def trust(self):
        (self.root/'etc').mkdir(exist_ok=True)
        (self.root/'etc/dmr-headless-image').touch()
        from update_fixture import pi5
        pi5(self.root)
        config=self.root/'etc/mmdvm-dmr';config.mkdir(exist_ok=True)
        (config/'settings.json').write_text('LOCAL-BM-SECRET')
        trust=self.root/'etc/dmr-updates';trust.mkdir()
        (trust/'release-ed25519.der').write_bytes(self.public.read_bytes())
        (trust/'bootstrap.json').write_text(json.dumps({'schema':1,'product':bundle.PRODUCT,'key_id':hashlib.sha256(self.public.read_bytes()).hexdigest(),'minimum_sequence':10}))
        return trust
    def mutate(self, change=None, signed=None, extra=None, remove=None, attribute=None):
        output=self.root/('mutated-'+str(len(list(self.root.glob('mutated-*'))))+'.zip')
        with zipfile.ZipFile(self.package) as old:
            entries=[(copy.copy(item),old.read(item.filename)) for item in old.infolist()]
        if signed is not None:
            entries=[(item,signed if item.filename=='manifest.json' else data) for item,data in entries]
            message=self.root/'message.json';signature=self.root/'message.sig';message.write_bytes(signed)
            subprocess.run(['/usr/bin/openssl','pkeyutl','-sign','-rawin','-inkey',str(self.private),'-in',str(message),'-out',str(signature)],check=True,capture_output=True,timeout=10)
            entries=[(item,signature.read_bytes() if item.filename=='manifest.sig' else data) for item,data in entries]
        with zipfile.ZipFile(output,'w') as archive:
            for item,data in entries:
                if item.filename==remove:continue
                if change is not None:data=change(item.filename,data)
                if attribute is not None:attribute(item)
                archive.writestr(item,data)
            for name,data in (extra or []):archive.writestr(name,data)
        return output
    def metadata(self):
        with zipfile.ZipFile(self.package) as archive:return json.loads(archive.read('manifest.json'))

    def test_real_signature_verification_and_staging_preserve_configuration(self):
        verified=bundle.verify_bundle(self.package,self.public,10)
        self.assertEqual(verified.manifest['version'],self.version)
        self.assertEqual(verified.archive_sha256,hashlib.sha256(self.package.read_bytes()).hexdigest())
        self.trust();old_umask=os.umask(0o077)
        try:result=bundle.stage_bundle(self.package,self.root)
        finally:os.umask(old_umask)
        self.assertFalse(result['installed']);self.assertFalse(result['services_restarted'])
        self.assertFalse(result['configuration_modified'])
        self.assertEqual((self.root/'etc/mmdvm-dmr/settings.json').read_text(),'LOCAL-BM-SECRET')
        stage=self.root/'var/lib/dmr-updates/staging'/result['staged_id']
        self.assertEqual(stage.stat().st_mode&0o777,0o700)
        self.assertEqual((stage/'payload/dmr_dashboard/static/subdir').stat().st_mode&0o777,0o755)
        self.assertEqual((stage/'manifest.json').stat().st_mode&0o777,0o600)
        self.assertEqual((stage/'payload/dmr_dashboard/server.py').read_bytes(),(self.app/'server.py').read_bytes())
        self.assertEqual((stage/'payload/dmr_dashboard/server.py').stat().st_mode&0o777,0o644)
        self.assertFalse((self.root/'var/lib/dmr-updates/state.json').exists())

    def test_real_https_download_verifies_signature_and_rejects_downgrade_or_oversize(self):
        self.trust();payload=self.package.read_bytes();plain_hits=[]
        class Plain(BaseHTTPRequestHandler):
            def do_GET(server):
                plain_hits.append(server.path);server.send_response(200);server.end_headers();server.wfile.write(payload)
            def log_message(self,*args):pass
        plain=ThreadingHTTPServer(('127.0.0.1',0),Plain)
        class Secure(BaseHTTPRequestHandler):
            def do_GET(server):
                if server.path=='/redirect':
                    server.send_response(302);server.send_header('Location','http://127.0.0.1:'+str(plain.server_port)+'/package');server.end_headers()
                elif server.path=='/truncated':
                    server.send_response(200);server.send_header('Content-Length',str(len(payload)));server.end_headers();server.wfile.write(payload[:32])
                elif server.path=='/oversize':
                    server.send_response(200);server.send_header('Content-Length',str(bundle.MAX_ARCHIVE+1));server.end_headers()
                else:
                    server.send_response(200);server.send_header('Content-Length',str(len(payload)));server.end_headers();server.wfile.write(payload)
            def log_message(self,*args):pass
        secure=ThreadingHTTPServer(('127.0.0.1',0),Secure)
        server_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);server_context.load_cert_chain(str(Path(self.keys.name)/'tls.crt'),str(Path(self.keys.name)/'tls.pem'))
        secure.socket=server_context.wrap_socket(secure.socket,server_side=True)
        threads=[threading.Thread(target=server.serve_forever,daemon=True) for server in (plain,secure)]
        for thread in threads:thread.start()
        client_context=ssl.create_default_context(cafile=str(Path(self.keys.name)/'tls.crt'))
        try:
            origin='https://localhost:'+str(secure.server_port)
            with patch.object(bundle.ssl,'create_default_context',return_value=client_context):
                result=bundle.download_and_stage(origin+'/package',self.root)
                self.assertTrue(result['downloaded']);self.assertTrue(result['https_only']);self.assertFalse(result['installed'])
                existing=set((self.root/'var/lib/dmr-updates/staging').iterdir())
                with self.assertRaisesRegex(bundle.BundleError,'HTTPS required'):bundle.download_and_stage(origin+'/redirect',self.root)
                with self.assertRaisesRegex(bundle.BundleError,'download exceeds limit'):bundle.download_and_stage(origin+'/oversize',self.root)
                with self.assertRaisesRegex(bundle.BundleError,'truncated|download failed'):bundle.download_and_stage(origin+'/truncated',self.root)
            self.assertFalse(plain_hits)
            self.assertEqual(set((self.root/'var/lib/dmr-updates/staging').iterdir()),existing)
            self.assertEqual(list((self.root/'var/lib/dmr-updates/downloads').iterdir()),[])
            self.assertEqual((self.root/'etc/mmdvm-dmr/settings.json').read_text(),'LOCAL-BM-SECRET')
        finally:
            for server in (plain,secure):server.shutdown();server.server_close()
            for thread in threads:thread.join(timeout=2)

    def test_complete_runtime_tree_can_be_signed_verified_and_staged(self):
        runtime=Path(__file__).resolve().parents[1]/'dmr_dashboard'
        version=next(line.split('"')[1] for line in (runtime/'__init__.py').read_text().splitlines() if line.startswith('__version__'))
        complete=self.root/'complete-runtime.zip'
        built=bundle.build_bundle(runtime,self.private,complete,version,18)
        self.assertGreater(built['files'],100)
        self.trust();result=bundle.stage_bundle(complete,self.root)
        self.assertEqual(result['version'],version)
        self.assertEqual(result['files'],built['files'])
        self.assertFalse(result['installed'])
        stage=self.root/'var/lib/dmr-updates/staging'/result['staged_id']
        self.assertEqual((stage/'payload/dmr_dashboard/server.py').read_bytes(),(runtime/'server.py').read_bytes())

    def test_wrong_key_and_modified_manifest_fail_actual_signature_check(self):
        with self.assertRaisesRegex(bundle.BundleError,'Signature operation failed'):
            bundle.verify_bundle(self.package,self.other)
        changed=self.mutate(change=lambda name,data:data.replace(b'999',b'998') if name=='manifest.json' else data)
        with self.assertRaisesRegex(bundle.BundleError,'Signature operation failed'):
            bundle.verify_bundle(changed,self.public)

    def test_payload_tampering_is_rejected_after_valid_manifest_signature(self):
        changed=self.mutate(change=lambda name,data:(data[:-1]+bytes([data[-1]^1])) if name=='payload/dmr_dashboard/server.py' else data)
        with self.assertRaisesRegex(bundle.BundleError,'Signed file digest differs'):
            bundle.verify_bundle(changed,self.public)

    def test_signed_incompatible_product_kind_architecture_or_updater_are_refused(self):
        for key,value in (('product','other-product'),('kind','image'),('architecture','amd64'),('minimum_updater_schema',bundle.SCHEMA+1),('schema',True)):
            with self.subTest(key=key):
                metadata=self.metadata();metadata[key]=value
                changed=self.mutate(signed=json.dumps(metadata).encode())
                with self.assertRaises(bundle.BundleError):bundle.verify_bundle(changed,self.public)

    def test_sequence_floor_and_persistent_state_never_silently_reset(self):
        with self.assertRaises(bundle.BundleError):bundle.verify_bundle(self.package,self.public,17)
        with self.assertRaises(bundle.BundleError):bundle.verify_bundle(self.package,self.public,True)
        self.trust();state=self.root/'var/lib/dmr-updates/state.json';state.parent.mkdir(parents=True)
        for value in ({'schema':1,'highest_sequence':17},{'schema':1,'highest_sequence':'invalid'}):
            state.write_text(json.dumps(value))
            with self.assertRaises(bundle.BundleError):bundle.stage_bundle(self.package,self.root)
        self.assertFalse((state.parent/'staging').exists())

    def test_signed_traversal_and_configuration_paths_are_refused(self):
        for path in ('../etc/passwd','/etc/passwd','dmr_dashboard/static/../../settings.json','dmr_dashboard/static/auth.sqlite','dmr_dashboard/.secret','dmr_dashboard/settings.json','dmr_dashboard\\static\\x'):
            with self.subTest(path=path):
                metadata=self.metadata();data=b'x';metadata['files'][path]={'bytes':1,'sha256':hashlib.sha256(data).hexdigest()}
                changed=self.mutate(signed=json.dumps(metadata).encode(),extra=[('payload/'+path,data)])
                with self.assertRaises(bundle.BundleError):bundle.verify_bundle(changed,self.public)
        self.assertFalse((self.root/'etc').exists())

    def test_duplicate_signed_json_keys_are_rejected(self):
        metadata=json.dumps(self.metadata()).encode();metadata=b'{"schema":1,'+metadata[1:]
        changed=self.mutate(signed=metadata)
        with self.assertRaises(bundle.BundleError):bundle.verify_bundle(changed,self.public)

    def test_duplicate_entries_symlinks_and_unlisted_payload_are_rejected(self):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',UserWarning)
            duplicate=self.mutate(extra=[('payload/dmr_dashboard/server.py',b'other')])
        with self.assertRaises(bundle.BundleError):bundle.verify_bundle(duplicate,self.public)
        def symlink(item):
            if item.filename=='payload/dmr_dashboard/server.py':item.create_system=3;item.external_attr=(stat.S_IFLNK|0o777)<<16
        linked=self.mutate(attribute=symlink)
        extra=self.mutate(extra=[('unexpected-file',b'x')])
        missing=self.mutate(remove='payload/dmr_dashboard/server.py')
        for changed in (linked,extra,missing):
            with self.assertRaises(bundle.BundleError):bundle.verify_bundle(changed,self.public)

    def test_archive_permission_bits_are_not_applied_to_staged_files(self):
        self.trust()
        def unsafe_mode(item):item.external_attr=(stat.S_IFREG|0o6777)<<16
        changed=self.mutate(attribute=unsafe_mode)
        result=bundle.stage_bundle(changed,self.root)
        path=self.root/'var/lib/dmr-updates/staging'/result['staged_id']/'payload/dmr_dashboard/server.py'
        self.assertEqual(path.stat().st_mode&0o7777,0o644)

    def test_archive_directory_limits_checked_before_zip_object_allocation(self):
        raw=bytearray(self.package.read_bytes());struct.pack_into('<HH',raw,len(raw)-14,bundle.MAX_FILES+3,bundle.MAX_FILES+3)
        changed=self.root/'oversized-directory.zip';changed.write_bytes(raw)
        with patch.object(bundle.zipfile,'ZipFile',side_effect=AssertionError('Should reject before parsing ZIP')):
            with self.assertRaises(bundle.BundleError):bundle.verify_bundle(changed,self.public)

    def test_missing_or_writable_trust_is_refused_without_staging(self):
        with self.assertRaises((OSError,bundle.BundleError)):bundle.stage_bundle(self.package,self.root)
        (self.root/'etc').mkdir(exist_ok=True);(self.root/'etc/dmr-headless-image').touch()
        with patch.object(bundle,'build_opener',side_effect=AssertionError('Network must not start without local trust')):
            with self.assertRaises((OSError,bundle.BundleError)):bundle.download_and_stage('https://example.invalid/update.zip',self.root)
        trust=self.trust();bootstrap=trust/'bootstrap.json';bootstrap.chmod(0o666)
        with self.assertRaises(bundle.BundleError):bundle.stage_bundle(self.package,self.root)
        self.assertFalse((self.root/'var/lib/dmr-updates/staging').exists())

    def test_key_rotation_cannot_bypass_the_pinned_bootstrap_identity(self):
        trust=self.trust();key=trust/'release-ed25519.der'
        other_package=self.root/'new-key-package.zip'
        bundle.build_bundle(self.app,Path(self.keys.name)/'other.pem',other_package,self.version,17)
        original=bundle._read_regular;replaced=False
        def read(path,*args,**kwargs):
            nonlocal replaced
            data=original(path,*args,**kwargs)
            if Path(path)==key and not replaced:
                replaced=True;key.write_bytes(self.other.read_bytes())
            return data
        with patch.object(bundle,'_read_regular',side_effect=read):
            with self.assertRaisesRegex(bundle.BundleError,'Trust key changed'):
                bundle.stage_bundle(other_package,self.root)
        self.assertFalse((self.root/'var/lib/dmr-updates/staging').exists())

    def test_version_mismatch_and_signed_size_error_are_refused(self):
        for mutate in ('version','size'):
            metadata=self.metadata()
            if mutate=='version':metadata['version']='0.1.0-preview.998-dev'
            else:metadata['files']['dmr_dashboard/server.py']['bytes']+=1
            changed=self.mutate(signed=json.dumps(metadata).encode())
            with self.assertRaises(bundle.BundleError):bundle.verify_bundle(changed,self.public)

    def test_builder_does_not_overwrite_outputs_or_accept_nonprivate_signing_keys(self):
        original=self.package.read_bytes()
        with self.assertRaises(FileExistsError):bundle.build_bundle(self.app,self.private,self.package,self.version,18)
        self.assertEqual(self.package.read_bytes(),original)
        key=self.root/'readable-private.pem';key.write_bytes(self.private.read_bytes());key.chmod(0o644)
        with self.assertRaises(bundle.BundleError):bundle.build_bundle(self.app,key,self.root/'refused.zip',self.version,18)
        self.assertFalse((self.root/'refused.zip').exists())
