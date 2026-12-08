"""Native Windows DPAPI and offline Docker signing smoke test; temporary keys only."""
import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile

@unittest.skipUnless(os.name=='nt','Windows CurrentUser DPAPI')
class WindowsReleaseSigningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project=Path(__file__).resolve().parents[1]
        spec=importlib.util.spec_from_file_location('operator_fixture',cls.project/'scripts/windows-release-signing.py')
        cls.operator=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.operator)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='dmr-release-signing-test-');self.root=Path(self.temp.name).resolve()
        self.assertEqual(self.root.parent,Path(tempfile.gettempdir()).resolve());self.assertTrue(self.root.name.startswith('dmr-release-signing-test-'))
    def tearDown(self):
        # Recursive cleanup is confined to this exact generated test directory.
        self.assertEqual(self.root.parent,Path(tempfile.gettempdir()).resolve());self.assertTrue(self.root.name.startswith('dmr-release-signing-test-'));self.temp.cleanup()
    def test_current_user_dpapi_roundtrip_and_tamper_rejection(self):
        secret=b'SYNTHETIC DPAPI TEST DATA'
        protected=self.operator.dpapi(secret,True)
        self.assertNotIn(secret,protected);self.assertEqual(self.operator.dpapi(protected,False),secret)
        changed=bytearray(protected);changed[-1]^=1
        with self.assertRaises(RuntimeError):self.operator.dpapi(bytes(changed),False)
    def test_private_identity_cannot_be_created_inside_repository(self):
        path=self.project/('.rejected-release-'+uuid.uuid4().hex+'.dpapi')
        with self.assertRaises(ValueError):self.operator.initialize(path,self.root/'public.der')
        self.assertFalse(path.exists());self.assertFalse((self.root/'public.der').exists())
    def test_offline_signing_real_public_verification_and_sequence_reservation(self):
        key=self.root/'identity.dpapi';public=self.root/'public.der'
        initialized=self.operator.initialize(key,public);before=key.read_bytes()
        self.assertTrue(initialized['encrypted']);self.assertNotIn(b'PRIVATE KEY',before)
        with self.assertRaises(FileExistsError):self.operator.initialize(key,public)
        self.assertEqual(key.read_bytes(),before)
        value=self.operator.read_identity(key);private=base64.b64decode(value['private_pem'])
        self.assertFalse(private in before)
        application=self.root/'application';application.mkdir()
        (application/'__init__.py').write_text('__version__ = "0.0.1-test"\n')
        (application/'server.py').write_text('# SYNTHETIC SERVER\n');(application/'control.py').write_text('# SYNTHETIC CONTROL\n')
        output=self.root/'release-1'
        result=self.operator.sign(key,application,output,'0.0.1-test',1,'https://updates.invalid/release-1/application.zip','preview')
        self.assertTrue(result['bundle_verified']);self.assertTrue(result['index_verified'])
        self.assertEqual((output/'release-ed25519.der').read_bytes(),public.read_bytes())
        with zipfile.ZipFile(output/'application.zip') as archive:
            for name in archive.namelist():
                content=archive.read(name);self.assertFalse(private in content);self.assertFalse(base64.b64encode(private) in content)
        for path in output.iterdir():
            content=path.read_bytes();self.assertFalse(private in content);self.assertFalse(base64.b64encode(private) in content)
        self.assertEqual(self.operator.info(key)['next_sequence'],2)
        with self.assertRaises(ValueError):self.operator.sign(key,application,self.root/'duplicate','0.0.1-test',1,'https://updates.invalid/x','preview')
        self.assertFalse((self.root/'duplicate').exists())
        with self.assertRaises(RuntimeError):self.operator.sign(key,application,self.root/'bad-release','0.0.2-test',2,'https://updates.invalid/x','preview')
        self.assertEqual(self.operator.info(key)['next_sequence'],3)
        renewed=self.operator.renew_index(key,output/'application.zip',self.root/'renewed-index','https://updates.invalid/release-1/application.zip','preview')
        self.assertTrue(renewed['index_verified']);self.assertTrue(renewed['bundle_unchanged']);self.assertEqual(renewed['archive_sha256'],result['archive_sha256']);self.assertEqual(self.operator.info(key)['next_sequence'],3)
        probe=subprocess.run([sys.executable,'-B',str(self.project/'scripts/windows-release-signing.py'),'info','--key-file',str(key)],capture_output=True,text=True,timeout=15)
        self.assertEqual(probe.returncode,0,probe.stderr);info=json.loads(probe.stdout)
        self.assertEqual(info['key_id'],initialized['key_id']);self.assertEqual(info['next_sequence'],3)
        self.assertNotIn('private_pem',probe.stdout)
    def test_process_lock_prevents_concurrent_identity_operation(self):
        key=self.root/'identity.dpapi';self.operator.initialize(key,self.root/'public.der')
        with self.operator.identity_lock(key):
            probe=subprocess.run([sys.executable,'-B',str(self.project/'scripts/windows-release-signing.py'),'info','--key-file',str(key)],capture_output=True,text=True,timeout=15)
        self.assertNotEqual(probe.returncode,0);self.assertNotIn('private_pem',probe.stdout+probe.stderr)
