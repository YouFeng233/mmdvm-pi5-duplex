"""Actual offline installer with ephemeral signatures; no production keys."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from dmr_dashboard import update_bundle,update_admin


@unittest.skipUnless(os.name=='posix' and os.geteuid()==0 and Path('/usr/bin/openssl').is_file(),'Linux root offline factory fixture')
class FactoryApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_update_bundle import UpdateBundleTests
        UpdateBundleTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        project=Path(__file__).resolve().parents[2]
        spec=importlib.util.spec_from_file_location('factory_application_fixture',project/'scripts/install-factory-application.py')
        self.installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.installer)
        self.app=self.root/'source/dmr_dashboard';self.app.mkdir(parents=True)
        self.version='0.1.0-preview.999-dev'
        for name,data in {'__init__.py':f'__version__ = "{self.version}"\r\n','server.py':'# SYNTHETIC SERVER\r\n','control.py':'# SYNTHETIC CONTROL\r\n'}.items():(self.app/name).write_bytes(data.encode())
        for name in self.installer.runtime.MODULES:shutil.copyfile(project/'dashboard/dmr_dashboard'/name,self.app/name)
        (self.app/'LICENSE').write_bytes(b'SYNTHETIC TEST LICENSE\r\n')
        self.archive=self.root/'application.zip';update_bundle.build_bundle(self.app,self.private,self.archive,self.version,17)
        self.image=self.root/'image';(self.image/'etc').mkdir(parents=True)
        (self.image/'etc/dmr-headless-image').touch();(self.image/'etc/dmr-image.json').write_text('{"identity_seed":false}')
        self.target=self.image/'opt/dmr-dashboard/dmr_dashboard';shutil.copytree(self.app,self.target)
        (self.target/'obsolete.py').write_text('# OLD MODULE\n')
        self.deploy=self.root/'deploy';self.deploy.mkdir()
        for name in ('dmr-app-update','update-entry.py','dmr-system-update','system-update-entry.py'):shutil.copyfile(project/'deploy'/name,self.deploy/name)
        self.trust=self.deploy/'update-trust';self.trust.mkdir();public=self.public.read_bytes();key_id=hashlib.sha256(public).hexdigest()
        (self.trust/'release-ed25519.der').write_bytes(public)
        (self.trust/'bootstrap.json').write_text(json.dumps({'schema':1,'product':update_bundle.PRODUCT,'key_id':key_id,'minimum_sequence':17}))
        (self.trust/'channel.json').write_text(json.dumps({'schema':1,'product':update_bundle.PRODUCT,'name':'preview','key_id':key_id,'index_url':'https://updates.invalid/preview.json'}))
        self.context=patch.dict(os.environ,{'DMR_IMAGE_BUILD':'1'});self.context.start()
        self.installer.runtime.install(self.image,self.app,self.deploy)
    def tearDown(self):self.context.stop();self.temp.cleanup()
    def seed(self,**kw):return self.installer.seed(self.image,self.app,self.deploy,self.archive,**kw)
    def test_exact_signed_bytes_replace_tree_after_text_newline_equivalence(self):
        signed=(self.app/'server.py').read_bytes();(self.app/'server.py').write_bytes(signed.replace(b'\r\n',b'\n'))
        self.app.chmod(0o777);(self.app/'server.py').chmod(0o666)
        (self.app/'LICENSE').write_bytes(b'SYNTHETIC TEST LICENSE\n')
        result=self.seed();self.assertTrue(result['exact_signed_bytes']);self.assertEqual(result['sequence'],17)
        self.assertEqual((self.target/'server.py').read_bytes(),signed);self.assertFalse((self.target/'obsolete.py').exists())
        self.assertEqual((self.target/'LICENSE').read_bytes(),b'SYNTHETIC TEST LICENSE\r\n')
        self.assertTrue(update_admin.runtime_ready(self.image));self.assertEqual(self.seed(verify_only=True),result)
        for name in self.installer.runtime.MODULES:
            self.assertEqual((self.image/'usr/lib/dmr-updater/dmr_dashboard'/name).read_bytes(),(self.target/name).read_bytes())
        for path in self.target.rglob('*'):self.assertEqual(path.stat().st_mode&0o777,0o755 if path.is_dir() else 0o644)
    def test_bad_signature_wrong_floor_and_changed_source_refused_before_switch(self):
        original=self.archive.read_bytes();before=(self.target/'server.py').read_bytes()
        bad=self.root/'bad-signature.zip'
        with zipfile.ZipFile(self.archive) as old,zipfile.ZipFile(bad,'w') as output:
            for item in old.infolist():
                raw=old.read(item.filename)
                if item.filename=='manifest.sig':raw=bytes([raw[0]^1])+raw[1:]
                output.writestr(item,raw)
        self.archive=bad
        with self.assertRaises(ValueError):self.seed()
        self.archive=self.root/'application.zip';self.assertEqual(self.archive.read_bytes(),original)
        bootstrap=self.image/'etc/dmr-updates/bootstrap.json';data=json.loads(bootstrap.read_text());data['minimum_sequence']=18;bootstrap.write_text(json.dumps(data))
        with self.assertRaises(ValueError):self.seed()
        data['minimum_sequence']=17;bootstrap.write_text(json.dumps(data));(self.app/'server.py').write_text('# SUBSTANTIVELY DIFFERENT\n')
        with self.assertRaises(ValueError):self.seed()
        self.assertEqual((self.target/'server.py').read_bytes(),before);self.assertTrue((self.target/'obsolete.py').exists())
    def test_source_extra_file_link_and_binary_change_refused(self):
        extra=self.app/'extra.py';extra.write_text('# EXTRA\n')
        with self.assertRaises(ValueError):self.seed()
        extra.unlink();extra.symlink_to(self.app/'server.py')
        with self.assertRaises(ValueError):self.seed()
        extra.unlink();asset=self.app/'asset.bin';asset.write_bytes(b'a\r\nb')
        self.archive=self.root/'binary-application.zip'
        update_bundle.build_bundle(self.app,self.private,self.archive,self.version,17);asset.write_bytes(b'a\nb')
        with self.assertRaises(ValueError):self.seed()
        self.assertTrue((self.target/'obsolete.py').exists())
    def test_configured_or_pending_image_refused_and_root_slash_never_allowed(self):
        for name in ('etc/mmdvm-dmr/settings.json','var/lib/dmr-updates/pending.json','var/backups/dmr-updates/private.json','var/lib/dmr-updates/uploads/incoming.zip','var/lib/dmr-updates/system-job.json'):
            path=self.image/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('{}')
            with self.assertRaises(ValueError):self.seed()
            path.unlink()
        with self.assertRaises(ValueError):self.installer.seed(Path('/'),self.app,self.deploy,self.archive)
        (self.image/'etc/dmr-image.json').write_text('{"identity_seed":"personal"}')
        with self.assertRaises(ValueError):self.seed()
    def test_verification_detects_application_record_and_frozen_runtime_tamper(self):
        self.seed();target=self.target/'server.py';before=target.read_bytes();target.write_text('# TAMPER\n')
        with self.assertRaises(ValueError):self.seed(verify_only=True)
        target.write_bytes(before);record=self.image/self.installer.RECORD;raw=record.read_bytes();record.write_text('{}')
        with self.assertRaises(ValueError):self.seed(verify_only=True)
        record.write_bytes(raw);frozen=self.image/'usr/lib/dmr-updater/dmr_dashboard/maintenance.py';frozen.write_text('# TAMPER\n')
        with self.assertRaises(ValueError):self.seed(verify_only=True)
    def test_old_tree_symlink_or_incomplete_previous_build_refused(self):
        bad=self.target/'bad.py';bad.symlink_to(self.app/'server.py')
        with self.assertRaises(ValueError):self.seed()
        bad.unlink();self.target.chmod(0o777)
        with self.assertRaises(ValueError):self.seed()
        self.target.chmod(0o755);(self.target.parent/'.factory-previous-interrupted').mkdir()
        with self.assertRaises(ValueError):self.seed()
        self.assertTrue((self.target/'obsolete.py').exists())
