"""Production admission and exact-byte staging, without live service mutation."""
import copy
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import runtime_migrate as migration
from runtime_bundle import RuntimeBundleError, digest
from runtime_store import RuntimeStore
from test_runtime_bundle import RuntimeBundleFixture

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Requires Linux and real OpenSSL')
class RuntimeMigrationAdmissionTests(RuntimeBundleFixture):
    def setUp(self):
        super().setUp();self.root=self.work/'device';shutil.copytree(self.factory,self.root)
        self.store=RuntimeStore(self.root)
        trust=self.root/'etc/dmr-updates';trust.mkdir(parents=True,exist_ok=True)
        (trust/'release-ed25519.der').write_bytes(self.public.read_bytes())
        (trust/'bootstrap.json').write_text(json.dumps({'schema':1,'product':'mmdvm-pi5-duplex','key_id':digest(self.public.read_bytes()),'minimum_sequence':123}))
        path=self.store.library/'runtime.json';meta=json.loads(path.read_text());meta['release_trust']={'configured':True,'key_id':digest(self.public.read_bytes())};path.write_text(json.dumps(meta))
        self.device={'model':'Synthetic Pi5','compatible':['raspberrypi,5-model-b','brcm,bcm2712'],'architecture':'arm64','os_id':'debian','os_major':'13'}
        self.guard=migration.DeviceLifecycle(self.store,package=self.package,backend=object())
        self.mock=patch.object(migration,'probe',return_value=self.device);self.mock.start();self.addCleanup(self.mock.stop)
    def test_plan_admission_does_not_establish_binding_or_consume_floor(self):
        self.guard.check();self.assertEqual(self.guard.verified.manifest['sequence'],1)
        self.assertFalse((self.store.state_dir/'device.json').exists());self.assertEqual(self.store.state()['floor'],0)
    def test_legacy_eol_plan_is_explicit_and_stays_read_only(self):
        from runtime_store import SYSTEM_LAUNCHER,SYSTEM_CRLF
        path=self.root/SYSTEM_LAUNCHER;path.write_bytes(SYSTEM_CRLF)
        meta_path=self.store.library/'runtime.json';meta=json.loads(meta_path.read_text());meta['files_sha256'][SYSTEM_LAUNCHER]=digest(SYSTEM_CRLF);meta_path.write_text(json.dumps(meta))
        self.guard.check()
        self.assertTrue(self.store.launcher_normalization(self.guard.verified))
        self.assertFalse((self.store.state_dir/'device.json').exists())
        self.assertEqual(self.store.state()['floor'],0);self.assertEqual(path.read_bytes(),SYSTEM_CRLF)
    def test_unapproved_launcher_change_is_rejected_before_binding(self):
        from runtime_store import SYSTEM_LAUNCHER,SYSTEM_CRLF
        path=self.root/SYSTEM_LAUNCHER;data=SYSTEM_CRLF+b'#unexpected\r\n';path.write_bytes(data)
        meta_path=self.store.library/'runtime.json';meta=json.loads(meta_path.read_text());meta['files_sha256'][SYSTEM_LAUNCHER]=digest(data);meta_path.write_text(json.dumps(meta))
        with self.assertRaisesRegex(RuntimeBundleError,'byte-identical'):self.guard.check(create_binding=True)
        self.assertFalse((self.store.state_dir/'device.json').exists());self.assertIsNone(self.store.state()['job'])

    def test_binding_retains_actual_device_and_key_for_recovery(self):
        self.guard.check(create_binding=True);path=self.store.state_dir/'device.json';before=path.read_bytes()
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        recovery=migration.DeviceLifecycle(self.store,recovery=True,backend=object());recovery.check()
        self.assertEqual(path.read_bytes(),before)
        with patch.object(migration,'probe',return_value={**self.device,'os_major':'14'}),self.assertRaisesRegex(RuntimeBundleError,'binding differs'):
            recovery.check()
        self.assertEqual(path.read_bytes(),before)
    def test_no_binding_recovery_is_not_implicitly_authorized(self):
        with self.assertRaisesRegex(RuntimeBundleError,'No established'):
            migration.DeviceLifecycle(self.store,recovery=True,backend=object()).check()
    def test_signed_target_mismatch_rejected_without_binding(self):
        with patch.object(migration,'probe',return_value={**self.device,'compatible':['raspberrypi,4-model-b']}),self.assertRaisesRegex(RuntimeBundleError,'does not match'):
            self.guard.check(create_binding=True)
        self.assertFalse((self.store.state_dir/'device.json').exists())
    def test_fixed_key_must_match_both_existing_runtime_and_bootstrap(self):
        path=self.store.library/'runtime.json';meta=json.loads(path.read_text());meta['release_trust']['key_id']='a'*64;path.write_text(json.dumps(meta))
        with self.assertRaisesRegex(RuntimeBundleError,'cannot rotate'):self.guard.check(create_binding=True)
        self.assertFalse((self.store.state_dir/'device.json').exists())
    def test_user_upload_replacement_cannot_change_staged_verified_bytes(self):
        source=self.work/'upload.zip';source.write_bytes(self.package.read_bytes())
        with migration.staged(self.store,source) as staged:
            source.write_bytes(b'replaced upload');self.assertEqual(staged.stat().st_mode&0o777,0o600)
            guard=migration.DeviceLifecycle(self.store,package=staged,backend=object());guard.check()
            self.assertEqual(guard.verified.archive_sha256,self.result['archive_sha256'])
        self.assertFalse(staged.exists())
    def test_bad_signature_has_no_binding_or_runtime_job_side_effect(self):
        source=self.work/'bad.zip';source.write_bytes(b'not-a-package')
        with migration.staged(self.store,source) as staged:
            guard=migration.DeviceLifecycle(self.store,package=staged,backend=object())
            with self.assertRaises(RuntimeBundleError):guard.check(create_binding=True)
        self.assertFalse((self.store.state_dir/'device.json').exists());self.assertIsNone(self.store.state()['job'])
    def test_unreviewed_input_capacity_never_deletes_or_overwrites(self):
        for i in range(32):(self.store.state_dir/('.input-'+str(i)+'.zip')).write_bytes(b'evidence')
        with self.assertRaisesRegex(RuntimeBundleError,'input retention'):
            with migration.staged(self.store,self.package):pass
        self.assertEqual(len(list(self.store.state_dir.glob('.input-*.zip'))),32)
    def test_uninstalled_entry_refuses_before_importing_deployed_code(self):
        with self.assertRaises(ValueError):migration.live_bootstrap()

if __name__=='__main__':unittest.main()
