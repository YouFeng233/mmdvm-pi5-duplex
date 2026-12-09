"""Offline factory trust provisioning: actual consumers, no production trust."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard import update_bundle,update_channel,update_admin

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Linux public trust factory fixtures')
class FactoryTrustTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_update_bundle import UpdateBundleTests
        UpdateBundleTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.image=self.root/'image';self.image.mkdir();(self.image/'etc').mkdir();(self.image/'etc/dmr-headless-image').touch()
        self.project=Path(__file__).resolve().parents[2];self.source=self.project/'dashboard/dmr_dashboard'
        self.deploy=self.root/'deploy';self.deploy.mkdir()
        for name in ('dmr-app-update','update-entry.py','dmr-system-update','system-update-entry.py'):shutil.copyfile(self.project/'deploy'/name,self.deploy/name)
        self.inputs=self.deploy/'update-trust';self.inputs.mkdir()
        self.metadata()
        spec=importlib.util.spec_from_file_location('factory_trust_fixture',self.project/'scripts/install-update-runtime.py')
        self.installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.installer)
        self.context=patch.dict(os.environ,{'DMR_IMAGE_BUILD':'1'});self.context.start()
    def tearDown(self):self.context.stop();self.temp.cleanup()
    def metadata(self,key=None,floor=10,url='https://updates.invalid/preview.json'):
        public=(key or self.public).read_bytes();key_id=hashlib.sha256(public).hexdigest()
        (self.inputs/'release-ed25519.der').write_bytes(public)
        (self.inputs/'bootstrap.json').write_text(json.dumps({'schema':1,'product':update_bundle.PRODUCT,'key_id':key_id,'minimum_sequence':floor}))
        (self.inputs/'channel.json').write_text(json.dumps({'schema':1,'product':update_bundle.PRODUCT,'name':'preview','key_id':key_id,'index_url':url}))
    def install(self):return self.installer.install(self.image,self.source,self.deploy)
    def test_public_factory_inputs_load_in_real_runtime_and_channel_consumers(self):
        previous=os.umask(0o077)
        try:result=self.install()
        finally:os.umask(previous)
        trust=self.image/'etc/dmr-updates'
        self.assertEqual(trust.stat().st_mode&0o777,0o755)
        for name in self.installer.TRUST_FILES:self.assertEqual((trust/name).stat().st_mode&0o777,0o644)
        key,key_id,floor=update_bundle._load_trust(self.image)
        self.assertEqual(key.read_bytes(),self.public.read_bytes());self.assertEqual(floor,10)
        self.assertEqual(update_channel.load_channel(self.image)['key_id'],key_id)
        status=update_admin.status(self.image)
        self.assertTrue(status['runtime_ready']);self.assertTrue(status['trust_ready']);self.assertTrue(status['channel_ready']);self.assertFalse(status['can_install'])
        self.assertEqual(result['release_trust']['key_id'],key_id)
        for name,digest in result['release_trust']['files_sha256'].items():self.assertEqual(hashlib.sha256((trust/name).read_bytes()).hexdigest(),digest)
        self.assertNotIn('PRIVATE KEY',str(result));self.assertNotIn('index_url',str(result))
    def test_absent_inputs_leave_trust_disabled_and_do_not_create_default_authority(self):
        shutil.rmtree(self.inputs)
        result=self.install();self.assertEqual(result['release_trust'],{'configured':False})
        self.assertFalse((self.image/'etc/dmr-updates').exists());self.assertFalse(update_admin.status(self.image)['trust_ready'])
    def test_rebuild_same_public_key_can_only_raise_floor_and_cannot_change_channel(self):
        self.install();trust=self.image/'etc/dmr-updates';before=(trust/'release-ed25519.der').read_bytes();runtime=(self.image/'usr/lib/dmr-updater/runtime.json').read_bytes()
        for options in ({'floor':9},{'key':self.other},{'url':'https://other.invalid/index.json'}):
            self.metadata(**options)
            with self.assertRaises(ValueError):self.install()
            self.assertEqual((trust/'release-ed25519.der').read_bytes(),before);self.assertEqual((self.image/'usr/lib/dmr-updater/runtime.json').read_bytes(),runtime)
        self.metadata(floor=11);self.assertEqual(self.install()['release_trust']['minimum_sequence'],11)
        self.assertEqual(update_bundle._load_trust(self.image)[2],11)
        shutil.rmtree(self.inputs)
        with self.assertRaises(ValueError):self.install()
        self.assertEqual((trust/'release-ed25519.der').read_bytes(),before)
    def test_bad_or_private_inputs_refused_before_any_runtime_write(self):
        bootstrap=self.inputs/'bootstrap.json';channel=self.inputs/'channel.json';key=self.inputs/'release-ed25519.der'
        cases=('wrong-key','private-key','extra-secret','duplicate','bool-floor','wrong-id','direct-url','http','query','credentials')
        for case in cases:
            self.metadata()
            if case=='wrong-key':key.write_bytes(b'x'*44)
            if case=='private-key':key.write_bytes(self.private.read_bytes())
            if case=='extra-secret':(self.inputs/'release.pem').write_bytes(self.private.read_bytes())
            if case=='duplicate':bootstrap.write_text('{"schema":1,"schema":1}')
            if case in ('bool-floor','wrong-id'):
                value=json.loads(bootstrap.read_text());value['minimum_sequence' if case=='bool-floor' else 'key_id']=True if case=='bool-floor' else '0'*64;bootstrap.write_text(json.dumps(value))
            if case=='direct-url':
                value=json.loads(channel.read_text());value['bundle_url']=value.pop('index_url');channel.write_text(json.dumps(value))
            if case in ('http','query','credentials'):
                url={'http':'http://updates.invalid/x','query':'https://updates.invalid/x?token=private','credentials':'https://user:secret@updates.invalid/x'}[case]
                self.metadata(url=url)
            with self.subTest(case=case),self.assertRaises(ValueError):self.install()
            self.assertFalse((self.image/'usr').exists())
            (self.inputs/'release.pem').unlink(missing_ok=True)
    def test_existing_configuration_history_or_snapshots_are_not_factory_images(self):
        for name in self.installer.PRIVATE:
            path=self.image/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('SYNTHETIC-PRIVATE')
            with self.subTest(name=name),self.assertRaises(ValueError):self.install()
            self.assertFalse((self.image/'usr').exists());path.unlink()
        backup=self.image/'var/backups/dmr-updates';backup.mkdir(parents=True,exist_ok=True);(backup/'private.txt').write_text('SYNTHETIC-PRIVATE')
        with self.assertRaises(ValueError):self.install()
        self.assertFalse((self.image/'usr').exists())
    def test_linked_source_destination_or_untrusted_existing_file_is_refused(self):
        key=self.inputs/'release-ed25519.der';key.unlink();key.symlink_to(self.public)
        with self.assertRaises(OSError):self.install()
        key.unlink();self.metadata()
        outside=self.root/'outside';outside.mkdir();target=self.image/'etc/dmr-updates';target.symlink_to(outside,target_is_directory=True)
        with self.assertRaises(ValueError):self.install()
        self.assertFalse(list(outside.iterdir()));target.unlink()
        self.install();(target/'bootstrap.json').chmod(0o666)
        before=(self.image/'usr/lib/dmr-updater/runtime.json').read_bytes()
        with self.assertRaises(ValueError):self.install()
        self.assertEqual((self.image/'usr/lib/dmr-updater/runtime.json').read_bytes(),before)
    def test_factory_context_flag_is_required_even_with_valid_public_inputs(self):
        with patch.dict(os.environ,{'DMR_IMAGE_BUILD':'0'}),self.assertRaises(ValueError):self.install()
        self.assertFalse((self.image/'usr').exists())

    def test_vm_helper_validates_factory_profile_before_test_replacement(self):
        self.install()
        spec=importlib.util.spec_from_file_location('factory_vm_helper',self.project/'scripts/application-update-selftest.py')
        helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
        result=helper.verify_factory_trust(self.image);self.assertTrue(result['configured'])
        self.assertEqual(result['key_id'],update_bundle._load_trust(self.image)[1])
        path=self.image/'etc/dmr-updates/bootstrap.json';value=json.loads(path.read_text());value['minimum_sequence']+=1;path.write_text(json.dumps(value))
        with self.assertRaises(RuntimeError):helper.verify_factory_trust(self.image)

    def test_explicit_channel_transition_only_allows_clean_offline_same_key(self):
        self.install();(self.image/'etc/dmr-image.json').write_text('{"identity_seed":false}')
        original=(self.image/'etc/dmr-updates/release-ed25519.der').read_bytes()
        channel=self.inputs/'channel.json';value=json.loads(channel.read_text());value['name']='stable';value['index_url']='https://updates.invalid/stable.json';channel.write_text(json.dumps(value))
        with self.assertRaises(ValueError):self.install()
        self.installer.transition_factory_channel(self.image,self.deploy)
        self.assertEqual((self.image/'etc/dmr-updates/release-ed25519.der').read_bytes(),original)
        self.install();self.assertEqual(update_channel.load_channel(self.image)['name'],'stable')
        config=self.image/'etc/mmdvm-dmr';config.mkdir();(config/'configured').touch()
        with self.assertRaises(ValueError):self.installer.transition_factory_channel(self.image,self.deploy)
        with self.assertRaises(ValueError):self.installer.transition_factory_channel(Path('/'),self.deploy)
