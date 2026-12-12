"""Signed runtime package tests: real OpenSSL, without touching a live root."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('runtime_bundle',ROOT/'scripts/runtime_bundle.py')
bundle=importlib.util.module_from_spec(spec);sys.modules[spec.name]=bundle;spec.loader.exec_module(bundle)

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Requires Linux and real OpenSSL')
class RuntimeBundleFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage=tempfile.TemporaryDirectory();cls.base=Path(cls.storage.name)
        cls.factory=cls.base/'factory';cls.factory.mkdir()
        installer=ROOT/'scripts/install-update-runtime.py'
        spec=importlib.util.spec_from_file_location('runtime_factory',installer)
        factory=importlib.util.module_from_spec(spec);spec.loader.exec_module(factory)
        previous=os.environ.get('DMR_IMAGE_BUILD');os.environ['DMR_IMAGE_BUILD']='1'
        try:factory.install(cls.factory,ROOT/'dashboard/dmr_dashboard',ROOT/'deploy')
        finally:
            if previous is None:os.environ.pop('DMR_IMAGE_BUILD',None)
            else:os.environ['DMR_IMAGE_BUILD']=previous
        cls.key=cls.base/'key.pem';cls.public=cls.base/'key.der'
        bundle.openssl(['genpkey','-algorithm','ED25519','-out',str(cls.key)])
        cls.key.chmod(0o600)
        bundle.openssl(['pkey','-in',str(cls.key),'-pubout','-outform','DER','-out',str(cls.public)])
        cls.targets=[{'compatible':'raspberrypi,5-model-b','architecture':'arm64','os_id':'debian','os_major':'13'}]
        cls.package=cls.base/'runtime.zip'
        cls.result=bundle.build(cls.factory,cls.key,cls.package,'0.1.2-dev.4',1,cls.targets)
        with zipfile.ZipFile(cls.package) as archive:
            cls.members={i.filename:(copy.copy(i),archive.read(i)) for i in archive.infolist()}
        cls.metadata=json.loads(cls.members['manifest.json'][1])

    @classmethod
    def tearDownClass(cls):cls.storage.cleanup()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=self.base);self.work=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def test_signed_worker_excludes_sip_without_dashboard_imports(self):
        verified=bundle.verify(self.package,self.public,0)
        for name,data in verified.payload.items():
            path=self.work/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        # Run only the files that will be available to the independent updater.
        code=r"""
import fcntl, os, sys
from pathlib import Path
root=Path.cwd()
sys.path.insert(0,str(root/'usr/lib/dmr-updater'))
from dmr_dashboard.update_worker import sip_idle, WorkerError
def denied():
    try:
        with sip_idle(root):
            raise AssertionError('Maintenance allowed during SIP activity')
    except WorkerError:
        pass
with sip_idle(root):
    pass
policy=root/'etc/mmdvm-dmr/sip-policy'
policy.parent.mkdir(parents=True,exist_ok=True)
policy.write_text('trial-v1')
denied()
runtime=root/'run/dmr-sip-line'
runtime.mkdir(parents=True)
for state in ('armed','in-call','arming','unknown'):
    (runtime/'state').write_text(state)
    denied()
(runtime/'state').write_text('standby')
fd=os.open(runtime,os.O_DIRECTORY|os.O_RDONLY)
try:
    fcntl.flock(fd,fcntl.LOCK_SH)
    denied()
    fcntl.flock(fd,fcntl.LOCK_UN)
    with sip_idle(root):
        try:
            fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise AssertionError('SIP arm allowed during maintenance')
    fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
finally:
    os.close(fd)
"""
        subprocess.run([sys.executable,'-I','-B','-c',code],cwd=self.work,check=True,timeout=15)

    def repack(self,change=None,metadata=None,sign=False,extra=None,remove=None):
        entries=copy.deepcopy(self.members)
        if change:change(entries)
        if metadata is not None:
            entries['manifest.json']=(entries['manifest.json'][0],metadata)
            if sign:
                source=self.work/'manifest';source.write_bytes(metadata);signature=self.work/'signature'
                bundle.openssl(['pkeyutl','-sign','-rawin','-inkey',str(self.key),'-in',str(source),'-out',str(signature)])
                entries['manifest.sig']=(entries['manifest.sig'][0],signature.read_bytes())
        if remove:entries.pop(remove)
        result=self.work/'changed.zip'
        with zipfile.ZipFile(result,'w') as archive:
            for info,data in entries.values():archive.writestr(info,data)
            if extra:
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore',UserWarning);archive.writestr(*extra)
        return result
    def reject(self,path,**kwargs):
        with self.assertRaises(bundle.RuntimeBundleError):bundle.verify(path,kwargs.pop('key',self.public),**kwargs)
    def manifest_rejected(self,value):
        self.reject(self.repack(metadata=json.dumps(value).encode(),sign=True))

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Requires Linux and real OpenSSL')
class RuntimeBundleTests(RuntimeBundleFixture):
    def test_roundtrip_exact_payload_and_explicit_noninstallation(self):
        result=bundle.verify(self.package,self.public)
        self.assertEqual(set(result.payload),bundle.PATHS)
        self.assertEqual(len(result.payload),13)
        self.assertEqual(result.archive_sha256,self.result['archive_sha256'])
        self.assertIs(self.result['installed'],False)
        for name,data in result.payload.items():self.assertEqual(data,(self.factory/name).read_bytes())
        self.assertFalse((self.factory/'etc/mmdvm-dmr/configured').exists())

    def test_reproducible_signed_package(self):
        second=self.work/'second.zip'
        bundle.build(self.factory,self.key,second,'0.1.2-dev.4',1,self.targets)
        self.assertEqual(second.read_bytes(),self.package.read_bytes())

    def test_payload_change_cannot_pass_signature_and_hash(self):
        name='payload/'+sorted(bundle.PATHS)[0]
        self.reject(self.repack(change=lambda e:e.__setitem__(name,(e[name][0],e[name][1]+b'\n#tamper'))))

    def test_unsigned_manifest_edit_rejected(self):
        value=copy.deepcopy(self.metadata);value['version']='9.0.0'
        self.reject(self.repack(metadata=json.dumps(value).encode()))

    def test_wrong_ed25519_key_rejected(self):
        key=self.work/'other.pem';public=self.work/'other.der'
        bundle.openssl(['genpkey','-algorithm','ED25519','-out',str(key)])
        bundle.openssl(['pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public)])
        self.reject(self.package,key=public)

    def test_application_kind_even_when_signed_is_rejected(self):
        value=copy.deepcopy(self.metadata);value['kind']='application';self.manifest_rejected(value)

    def test_duplicate_archive_member_rejected(self):
        self.reject(self.repack(extra=self.members['manifest.sig']))

    def test_unlisted_path_and_missing_path_rejected(self):
        self.reject(self.repack(extra=('payload/../../etc/passwd',b'x')))
        self.reject(self.repack(remove='payload/'+sorted(bundle.PATHS)[0]))

    def test_unsupported_archive_compression_rejected(self):
        name='payload/'+sorted(bundle.PATHS)[0]
        def change(entries):entries[name][0].compress_type=zipfile.ZIP_BZIP2
        self.reject(self.repack(change=change))

    def test_symlink_archive_member_rejected(self):
        name='payload/'+sorted(bundle.PATHS)[0]
        def change(entries):entries[name][0].external_attr=(stat.S_IFLNK|0o777)<<16
        self.reject(self.repack(change=change))

    def test_stale_sequence_and_boolean_floor_rejected(self):
        self.reject(self.package,floor=1);self.reject(self.package,floor=True)
        value=copy.deepcopy(self.metadata);value['sequence']=True;self.manifest_rejected(value)

    def test_schema_boolean_and_unknown_field_rejected(self):
        value=copy.deepcopy(self.metadata);value['schema']=True;self.manifest_rejected(value)
        value=copy.deepcopy(self.metadata);value['unexpected']=1;self.manifest_rejected(value)

    def test_duplicate_json_and_nonfinite_rejected(self):
        raw=self.members['manifest.json'][1].strip()
        self.reject(self.repack(metadata=b'{"schema":1,'+raw[1:],sign=True))
        self.reject(self.repack(metadata=raw[:-1]+b',"unexpected":NaN}',sign=True))

    def test_public_key_must_be_regular_and_not_writable_by_others(self):
        public=self.work/'unsafe.der';public.write_bytes(self.public.read_bytes());public.chmod(0o666)
        self.reject(self.package,key=public)
        public.unlink();public.symlink_to(self.public)
        with self.assertRaises(OSError):bundle.verify(self.package,public)

    def test_non_ed25519_public_key_rejected(self):
        public=self.work/'bad.der';public.write_bytes(b'wrong');self.reject(self.package,key=public)

    def test_targets_architecture_and_type_rejected(self):
        value=copy.deepcopy(self.metadata);value['targets'][0]['architecture']='amd64';self.manifest_rejected(value)
        value=copy.deepcopy(self.metadata);value['targets'][0]['os_major']=13;self.manifest_rejected(value)

    def test_modes_and_unbounded_file_rejected(self):
        name=sorted(bundle.PATHS)[0]
        value=copy.deepcopy(self.metadata);value['files'][name]['mode']=0o777;self.manifest_rejected(value)
        value=copy.deepcopy(self.metadata);value['files'][name]['bytes']=bundle.MAX_FILE+1;self.manifest_rejected(value)

    def test_valid_signed_but_incompatible_python_refused(self):
        name=next(n for n in sorted(bundle.PATHS) if n.endswith('.py'));data=b'def broken(\n'
        value=copy.deepcopy(self.metadata);value['files'][name]['bytes']=len(data);value['files'][name]['sha256']=bundle.digest(data)
        member='payload/'+name
        self.reject(self.repack(change=lambda e:e.__setitem__(member,(e[member][0],data)),metadata=json.dumps(value).encode(),sign=True))

    def test_private_key_permissions_and_existing_output_refused(self):
        key=self.work/'unsafe.pem';key.write_bytes(self.key.read_bytes());key.chmod(0o644)
        with self.assertRaises(bundle.RuntimeBundleError):bundle.build(self.factory,key,self.work/'out.zip','1.0.0',2,self.targets)
        with self.assertRaises(FileExistsError):bundle.build(self.factory,self.key,self.package,'1.0.0',2,self.targets)
        self.assertEqual(bundle.verify(self.package,self.public).manifest['sequence'],1)

    def test_builder_requires_complete_factory_integrity(self):
        factory=self.work/'factory';shutil.copytree(self.factory,factory)
        target=factory/next(iter(bundle.PATHS));target.write_bytes(b'tampered')
        with self.assertRaises(bundle.RuntimeBundleError):bundle.build(factory,self.key,self.work/'out.zip','1.0.0',2,self.targets)
        self.assertFalse((self.work/'out.zip').exists())

    def test_signature_must_be_exactly_64_bytes(self):
        for size in (0,63,65):
            with self.subTest(size=size):
                path=self.repack(change=lambda e:e.__setitem__('manifest.sig',(e['manifest.sig'][0],b'x'*size)))
                self.reject(path);path.unlink()

    def test_signed_file_sizes_and_fixed_name_set_are_enforced(self):
        name=sorted(bundle.PATHS)[0]
        value=copy.deepcopy(self.metadata);value['files'][name]['bytes']+=1;self.manifest_rejected(value)
        value=copy.deepcopy(self.metadata);value['files']['etc/unlisted']=value['files'].pop(name);self.manifest_rejected(value)

    def test_invalid_versions_and_recording_schema_rejected(self):
        for version in ('1.2','1.2.3/escape','1x2x3','1.2.3\n',True):
            with self.subTest(version=version):
                value=copy.deepcopy(self.metadata);value['version']=version;self.manifest_rejected(value)
        value=copy.deepcopy(self.metadata);value['recording_maintenance_schema']=True;self.manifest_rejected(value)

    def test_builder_rejects_boolean_factory_schema(self):
        factory=self.work/'factory';shutil.copytree(self.factory,factory)
        path=factory/(bundle.LIBRARY+'runtime.json');value=json.loads(path.read_text());value['schema']=True;path.write_text(json.dumps(value))
        with self.assertRaises(bundle.RuntimeBundleError):bundle.build(factory,self.key,self.work/'out.zip','1.0.0',2,self.targets)

    def test_verification_does_not_execute_signed_python(self):
        marker=self.work/'must-not-exist';data=('from pathlib import Path\nPath('+repr(str(marker))+').touch()\n').encode()
        name=next(n for n in sorted(bundle.PATHS) if n.endswith('.py'));value=copy.deepcopy(self.metadata)
        value['files'][name]['bytes']=len(data);value['files'][name]['sha256']=bundle.digest(data);member='payload/'+name
        path=self.repack(change=lambda e:e.__setitem__(member,(e[member][0],data)),metadata=json.dumps(value).encode(),sign=True)
        bundle.verify(path,self.public);self.assertFalse(marker.exists())

if __name__=='__main__':unittest.main()