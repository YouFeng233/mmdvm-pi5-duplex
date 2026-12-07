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
