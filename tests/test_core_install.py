import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('core_install',Path(__file__).resolve().parents[1]/'scripts/install-core.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)

class CoreInstallTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name)
        self.artifacts=self.root/'artifacts';self.artifacts.mkdir()
        self.lock=self.root/'upstream.lock.json';self.patch=self.root/'host.patch';self.patch.write_bytes(b'test-patch')
        lock={'host':{'repository':'https://example.invalid/host','commit':'a'*40,'binary':'MMDVM-Host'},'gateway':{'repository':'https://example.invalid/gateway','commit':'b'*40,'binary':'DMRGateway'}}
        self.lock.write_text(json.dumps(lock))
        build={'architecture':'aarch64','host_patch_sha256':hashlib.sha256(self.patch.read_bytes()).hexdigest(),'projects':{}}
        for name,pinned in lock.items():
            header=bytearray(64);header[:6]=b'\x7fELF\x02\x01';struct.pack_into('<H',header,18,183)
            path=self.artifacts/pinned['binary'];path.write_bytes(bytes(header)+name.encode())
            build['projects'][name]={**pinned,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        self.build=build;self.save()
    def tearDown(self):self.temporary.cleanup()
    def save(self):(self.artifacts/'build-result.json').write_text(json.dumps(self.build))
    def test_verified_binaries_installed_with_manifest_hash(self):
        destination=self.root/'bin';result=core.install(self.artifacts,self.lock,self.patch,destination)
        self.assertEqual(result,self.build)
        for item in result['projects'].values():self.assertEqual(hashlib.sha256((destination/item['binary']).read_bytes()).hexdigest(),item['sha256'])
    def test_stale_patch_and_lock_rejected(self):
        self.patch.write_bytes(b'new-patch')
        with self.assertRaises(ValueError):core.verify(self.artifacts,self.lock,self.patch)
        self.patch.write_bytes(b'test-patch');self.build['projects']['host']['commit']='c'*40;self.save()
        with self.assertRaises(ValueError):core.verify(self.artifacts,self.lock,self.patch)
    def test_wrong_architecture_rejected_even_with_matching_digest(self):
        path=self.artifacts/'MMDVM-Host';data=bytearray(path.read_bytes());struct.pack_into('<H',data,18,62);path.write_bytes(data)
        self.build['projects']['host']['sha256']=hashlib.sha256(data).hexdigest();self.save()
        with self.assertRaises(ValueError):core.verify(self.artifacts,self.lock,self.patch)
    def test_tampered_gateway_rejected_before_host_is_replaced(self):
        destination=self.root/'bin';destination.mkdir();(destination/'MMDVM-Host').write_bytes(b'existing-host')
        (self.artifacts/'DMRGateway').write_bytes(b'tampered')
        with self.assertRaises(ValueError):core.install(self.artifacts,self.lock,self.patch,destination)
        self.assertEqual((destination/'MMDVM-Host').read_bytes(),b'existing-host')

    def privacy_build(self):
        project=self.root/'source'
        for name in (*core.PRIVACY_SOURCES, 'patches/host-rf-privacy-experimental.patch'):
            path=project/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(name.encode())
        self.build.update(experimental_rf_privacy=True,
            privacy_patch_sha256=hashlib.sha256((project/'patches/host-rf-privacy-experimental.patch').read_bytes()).hexdigest(),
            native_sha256={name:hashlib.sha256((project/name).read_bytes()).hexdigest() for name in core.PRIVACY_SOURCES},
            capabilities=dict(core.PRIVACY_CAPABILITIES))
        self.save();return project

    def test_privacy_requires_explicit_corresponding_source(self):
        project=self.privacy_build()
        with self.assertRaises(ValueError):core.verify(self.artifacts,self.lock,self.patch)
        self.assertEqual(core.verify(self.artifacts,self.lock,self.patch,project),self.build)
        destination=self.root/'private-bin'
        core.install(self.artifacts,self.lock,self.patch,destination,project)
        self.assertEqual((destination/'MMDVM-Host').read_bytes(),(self.artifacts/'MMDVM-Host').read_bytes())

    def test_privacy_source_or_patch_mismatch_rejected_before_install(self):
        project=self.privacy_build();destination=self.root/'bin';destination.mkdir()
        previous=destination/'MMDVM-Host';previous.write_bytes(b'existing-host')
        for name in (*core.PRIVACY_SOURCES, 'patches/host-rf-privacy-experimental.patch'):
            with self.subTest(name=name):
                path=project/name;original=path.read_bytes();path.write_bytes(b'changed')
                with self.assertRaises(ValueError):core.install(self.artifacts,self.lock,self.patch,destination,project)
                self.assertEqual(previous.read_bytes(),b'existing-host');path.write_bytes(original)

    def test_privacy_missing_extra_sources_and_old_capabilities_rejected(self):
        project=self.privacy_build();original=json.loads(json.dumps(self.build))
        variants=[{'experimental_rf_privacy':False}, {'experimental_rf_privacy':1},
            {'native_sha256':{}}, {'native_sha256':{**original['native_sha256'],'../untrusted':'0'*64}},
            {'capabilities':{**core.PRIVACY_CAPABILITIES,'schema':True}},
            {'capabilities':{**core.PRIVACY_CAPABILITIES,'privacy_transaction_guard':False}}]
        for change in variants:
            with self.subTest(change=change):
                self.build={**original,**change};self.save()
                with self.assertRaises(ValueError):core.verify(self.artifacts,self.lock,self.patch,project)
        for field in ('experimental_rf_privacy','privacy_patch_sha256','native_sha256','capabilities'):
            self.build=dict(original);del self.build[field];self.save()
            with self.subTest(missing=field),self.assertRaises(ValueError):core.verify(self.artifacts,self.lock,self.patch,project)

    def test_baseline_cannot_satisfy_explicit_privacy_request(self):
        with self.assertRaises(ValueError):core.verify(self.artifacts,self.lock,self.patch,self.root)

    def test_extension_metadata_cannot_be_silently_ignored(self):
        for field,value in [('experimental_rf_privacy',False),('privacy_patch_sha256','0'*64),('native_sha256',{}),('capabilities',{})]:
            with self.subTest(field=field):
                self.build[field]=value;self.save()
                with self.assertRaises(ValueError):core.verify(self.artifacts,self.lock,self.patch)
                del self.build[field]
