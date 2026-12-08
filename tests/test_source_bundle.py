import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/(name+'.py'))
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value
verifier=module('verify-source-bundle');packer=module('prepare-source-bundle')

class SourceBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.project=self.root/'project';self.bundle=self.root/'baseline';self.bundle.mkdir()
        lock={'host':{'commit':'a'*40},'gateway':{'commit':'b'*40}}
        files={'upstream.lock.json':json.dumps(lock).encode(),'host-dmr-only.patch':b'base','build-dmr.py':b'build',
            'host-'+('a'*40)+'.tar.gz':b'host-archive','gateway-'+('b'*40)+'.tar.gz':b'gateway-archive'}
        for name,data in files.items():(self.bundle/name).write_bytes(data)
        for name,source in [('upstream.lock.json','upstream.lock.json'),('patches/host-dmr-only.patch','host-dmr-only.patch'),('scripts/build-dmr.py','build-dmr.py')]:
            path=self.project/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(files[source])
        for name in verifier.PRIVACY_FILES:
            path=self.project/name
            if not path.exists():path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(name.encode())
        self.manifest={'upstreams':lock,'sha256':{name:hashlib.sha256(data).hexdigest() for name,data in files.items()}}
        self.write_manifest(self.bundle,self.manifest)
    def tearDown(self):self.temp.cleanup()
    def write_manifest(self,bundle,manifest):(bundle/'source-manifest.json').write_text(json.dumps(manifest))
    def private_bundle(self):
        output=self.root/'privacy';packer.prepare(self.bundle,self.project,output,True);return output
    def test_old_bundle_and_complete_experimental_bundle(self):
        self.assertTrue(verifier.verify(self.bundle,self.project)['passed'])
        output=self.private_bundle();result=verifier.verify(output,self.project,True)
        self.assertEqual(result['source_files'],5+len(verifier.PRIVACY_FILES))
        self.assertTrue((output/'vendor/radiofoundry-ambe/LICENSE').is_file())
    def test_mode_mismatch_rejected_in_both_directions(self):
        with self.assertRaises(ValueError):verifier.verify(self.bundle,self.project,True)
        with self.assertRaises(ValueError):verifier.verify(self.private_bundle(),self.project)
    def test_missing_source_and_extra_manifest_path_rejected(self):
        output=self.private_bundle();manifest=json.loads((output/'source-manifest.json').read_text())
        name=verifier.PRIVACY_FILES[0];digest=manifest['sha256'].pop(name);self.write_manifest(output,manifest)
        with self.assertRaises(ValueError):verifier.verify(output,self.project,True)
        manifest['sha256'][name]=digest;manifest['sha256']['../unexpected']='0'*64;self.write_manifest(output,manifest)
        with self.assertRaises(ValueError):verifier.verify(output,self.project,True)
    def test_rehashed_tampering_still_differs_from_current_source(self):
        output=self.private_bundle();manifest=json.loads((output/'source-manifest.json').read_text())
        for name in verifier.PRIVACY_FILES:
            with self.subTest(name=name):
                path=output/name;original=path.read_bytes();path.write_bytes(b'stale')
                manifest['sha256'][name]=hashlib.sha256(b'stale').hexdigest();self.write_manifest(output,manifest)
                with self.assertRaises(ValueError):verifier.verify(output,self.project,True)
                path.write_bytes(original);manifest['sha256'][name]=hashlib.sha256(original).hexdigest()
    def test_existing_output_and_tampered_upstream_refused(self):
        output=self.private_bundle()
        with self.assertRaises(FileExistsError):packer.prepare(self.bundle,self.project,output,True)
        (self.bundle/('host-'+('a'*40)+'.tar.gz')).write_bytes(b'bad')
        with self.assertRaises(ValueError):packer.prepare(self.bundle,self.project,self.root/'new',True)
        self.assertFalse((self.root/'new').exists())
