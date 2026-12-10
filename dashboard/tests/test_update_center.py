"""Real signatures and private uploads; service/apt actions are isolated fixtures."""
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import time
import unittest
from unittest.mock import patch
from dmr_dashboard import device_profile as devices,update_bundle as bundles,update_upload as uploads,update_admin as admin,system_updates as system
from dmr_dashboard.update_worker import UpdateWorker,RADIO,WorkerError
from test_update_worker import SimulatedServices,capabilities


@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').exists(),'Linux signing fixture')
class UpdateCenterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_app_transaction import ApplicationTransactionTests
        ApplicationTransactionTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        from test_update_admin import UpdateAdminTests
        UpdateAdminTests.setUp(self)
    def tearDown(self):self.temp.cleanup()
    def upload(self,action,data):return uploads.handle(self.root,action,data,runner=self.runner)
    def begin(self,payload=None):
        payload=self.package.read_bytes() if payload is None else payload
        return self.upload('begin',{'bytes':len(payload)})['upload_id']
    def send(self,identifier,payload):
        for offset in range(0,len(payload),uploads.CHUNK):
            chunk=payload[offset:offset+uploads.CHUNK]
            answer=self.upload('chunk',{'upload_id':identifier,'offset':offset,'data':base64.b64encode(chunk).decode()})
            self.assertEqual(answer['received_bytes'],offset+len(chunk))
    def test_upload_verifies_real_signature_preserves_settings_and_never_installs(self):
        # Use multiple chunks, including a non-divisible final chunk.
        asset=self.source/'public.bin';asset.write_bytes(os.urandom(12001));package=self.root/'large.zip'
        bundles.build_bundle(self.source,self.private,package,'0.1.0-test',19);payload=package.read_bytes()
        identifier=self.begin(payload);self.assertFalse(self.status()['can_install']);self.assertFalse(self.status()['can_fetch'])
        self.send(identifier,payload);result=self.upload('finish',{'upload_id':identifier})
        self.assertTrue(result['uploaded']);self.assertFalse(result['installed']);self.assertTrue(self.status()['can_install'])
        self.assertEqual(self.settings.read_bytes(),self.before);self.assertTrue((self.tx.target/'old.py').exists());self.assertFalse(self.starts())
        self.assertFalse((self.tx.base/'uploads/incoming.zip').exists())
    def test_upload_offset_size_signature_cancel_and_expiry_fail_closed(self):
        payload=self.package.read_bytes();identifier=self.begin()
        for data in ({'upload_id':identifier,'offset':1,'data':'eA=='},{'upload_id':identifier,'offset':0,'data':'!'},{'upload_id':'../escape','offset':0,'data':'eA=='},{'upload_id':identifier,'offset':0,'data':base64.b64encode(b'x'*(uploads.CHUNK+1)).decode()}):
            with self.assertRaises(ValueError):self.upload('chunk',data)
        with self.assertRaises(ValueError):self.begin()
        self.assertTrue(self.upload('cancel',{'upload_id':identifier})['cancelled'])
        identifier=self.begin(b'NOT A SIGNED ZIP');self.send(identifier,b'NOT A SIGNED ZIP')
        with self.assertRaises(ValueError):self.upload('finish',{'upload_id':identifier})
        self.assertFalse((self.tx.base/'uploads/incoming.zip').exists());self.assertFalse(self.starts())
        identifier=self.begin();meta=self.tx.base/'uploads/active.json';value=json.loads(meta.read_text());value['expires_at']=int(time.time())-1;meta.write_text(json.dumps(value));meta.chmod(0o600)
        with self.assertRaises(ValueError):self.upload('finish',{'upload_id':identifier})
        new=self.begin();self.assertNotEqual(identifier,new)
    def test_unknown_or_wrong_board_os_architecture_cannot_stage_or_install(self):
        device=devices.inventory(self.root);self.assertEqual(device['architecture'],'arm64');self.assertEqual(device['os_major'],'13')
        path=self.root/'sys/firmware/devicetree/base/compatible';original=path.read_bytes()
        for value in (b'raspberrypi,4-model-b\0',b'bananapi,bpi-m5\0',b'unknown,device\0'):
            path.write_bytes(value)
            with self.assertRaises(ValueError):bundles.stage_bundle(self.package,self.root)
            with self.assertRaises(ValueError):admin.queue_install(self.root,{'staged_id':self.stage},runner=self.runner)
        path.write_bytes(original)
        with patch('dmr_dashboard.device_profile.platform.machine',return_value='armv7l'):
            with self.assertRaises(ValueError):bundles.stage_bundle(self.package,self.root)
        release=self.root/'etc/os-release';release.write_text('ID=debian\nVERSION_ID=14\nVERSION_CODENAME=forky\n')
        with self.assertRaises(ValueError):bundles.stage_bundle(self.package,self.root)
        self.assertFalse(self.starts());self.assertEqual(self.settings.read_bytes(),self.before)
    def core_package(self):
        core=self.root/'core';core.mkdir();projects={}
        for name in ('MMDVM-Host','DMRGateway'):
            data=bytearray(128);data[:7]=b'\x7fELF\x02\x01\x01';struct.pack_into('<H',data,16,3);struct.pack_into('<H',data,18,183)
            (core/name).write_bytes(data);projects[name]={'binary':name,'version':name+' version SYNTHETIC','sha256':hashlib.sha256(data).hexdigest()}
        (core/'build-result.json').write_text(json.dumps({'projects':projects}))
        package=self.root/'native.zip';bundles.build_bundle(self.source,self.private,package,'0.1.0-test',20,core_directory=core)
        stage=bundles.stage_bundle(package,self.root)['staged_id']
        for name in ('MMDVM-Host','DMRGateway'):
            path=self.tx.target/'native'/name;path.parent.mkdir(exist_ok=True);path.write_bytes(b'OLD '+name.encode());path.chmod(0o755)
            link=self.root/'usr/local/bin'/name;link.parent.mkdir(parents=True,exist_ok=True);link.symlink_to('/opt/dmr-dashboard/dmr_dashboard/native/'+name)
        return package,stage
    def native_worker(self):
        services=SimulatedServices();services.values.update({unit:True for unit in RADIO})
        return UpdateWorker(self.root,services=services,probe=capabilities,health=lambda version:True)
    def test_native_package_requires_radio_confirmation_and_rolls_back_failed_health(self):
        package,stage=self.core_package()
        with self.assertRaises(ValueError):admin.queue_install(self.root,{'staged_id':stage},runner=self.runner)
        self.assertFalse(self.starts())
        self.assertTrue(admin.queue_install(self.root,{'staged_id':stage,'confirm_radio':True},runner=self.runner)['accepted'])
        worker=self.native_worker();original=copy.deepcopy(worker.services.values);worker.health=lambda version:False
        with patch('dmr_dashboard.native_update.preflight',return_value=None),self.assertRaises(WorkerError):worker.install(stage)
        self.assertEqual(worker.services.values,original);self.assertEqual((self.tx.target/'native/MMDVM-Host').read_bytes(),b'OLD MMDVM-Host')
        self.assertEqual(self.settings.read_bytes(),self.before)
    def test_native_transaction_success_modes_and_interrupted_recovery(self):
        package,stage=self.core_package();worker=self.native_worker();original=copy.deepcopy(worker.services.values)
        class Loss(BaseException):pass
        activate=worker.tx.activate
        def crash(identifier):activate(identifier);raise Loss()
        with patch('dmr_dashboard.native_update.preflight',return_value=None),patch.object(worker.tx,'activate',side_effect=crash),self.assertRaises(Loss):worker.install(stage)
        worker=UpdateWorker(self.root,services=worker.services,probe=capabilities,health=lambda version:True);worker.recover()
        self.assertEqual(worker.services.values,original);self.assertEqual((self.tx.target/'native/DMRGateway').read_bytes(),b'OLD DMRGateway')
        with patch('dmr_dashboard.native_update.preflight',return_value=None):self.assertTrue(worker.install(stage)['installed'])
        self.assertEqual((self.tx.target/'native/DMRGateway').stat().st_mode&0o777,0o755)
        self.assertTrue(any(any(unit in RADIO for unit in units) for verb,units in worker.services.commands if verb=='stop'))
    def test_identical_signed_cores_keep_radio_running_during_success_and_recovery(self):
        package,stage=self.core_package()
        for name in ('MMDVM-Host','DMRGateway'):
            (self.tx.target/'native'/name).write_bytes((self.root/'core'/name).read_bytes())
        worker=self.native_worker();original=copy.deepcopy(worker.services.values)
        class Loss(BaseException):pass
        activate=worker.tx.activate
        def crash(identifier):activate(identifier);raise Loss()
        with patch('dmr_dashboard.native_update.preflight',return_value=None),patch.object(worker.tx,'activate',side_effect=crash),self.assertRaises(Loss):worker.install(stage)
        worker=UpdateWorker(self.root,services=worker.services,probe=capabilities,health=lambda version:True);worker.recover()
        self.assertEqual(worker.services.values,original)
        self.assertFalse(any(any(unit in RADIO for unit in units) for verb,units in worker.services.commands))
        worker.services.commands.clear()
        with patch('dmr_dashboard.native_update.preflight',return_value=None) as check:self.assertTrue(worker.install(stage)['installed']);check.assert_called_once()
        self.assertEqual(worker.services.values,original)
        self.assertFalse(any(any(unit in RADIO for unit in units) for verb,units in worker.services.commands))

    def test_native_preflight_checks_versions_and_refuses_privacy_capability_loss(self):
        package,stage=self.core_package()
        from dmr_dashboard.native_update import preflight
        verified=bundles.verify_bundle(package,self.public);profile=verified.profile
        candidate=self.tx.target
        privacy=self.root/'etc/mmdvm-dmr/Privacy.json';privacy.write_text('{"enabled":true}');privacy.chmod(0o600)
        def run(args,**kwargs):
            if args[-1]=='--version':return subprocess.CompletedProcess(args,0,profile['components'][Path(args[0]).name]['version'],'')
            return subprocess.CompletedProcess(args,0,'{}','')
        with self.assertRaises(ValueError):preflight(candidate,profile,self.root,runner=run)
        def capable(args,**kwargs):
            if args[-1]=='--version':return run(args,**kwargs)
            caps={'schema':1,'experimental':True,'reverse_decryption':False,'rf_privacy_downlink':True,'privacy_transaction_guard':True,'algorithm':'dmra-aes256'}
            return subprocess.CompletedProcess(args,0,json.dumps(caps),'')
        preflight(candidate,profile,self.root,runner=capable)
        with self.assertRaises(ValueError):preflight(candidate,profile,self.root)
        wrong=lambda args,**kwargs:subprocess.CompletedProcess(args,0,'wrong version','')
        with self.assertRaises(ValueError):preflight(candidate,profile,self.root,runner=wrong)

    # Shared fixture helpers without inheriting the whole existing test class.
    def status(self):return admin.status(self.root,runner=self.runner)
    def starts(self):return [call for call in self.runner.calls if call[1]=='start']


@unittest.skipUnless(os.name=='posix','Linux package maintenance fixture')
class SystemMaintenanceTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        (self.root/'etc').mkdir();(self.root/'etc/dmr-headless-image').touch()
        from update_fixture import pi5
        pi5(self.root)
        source=self.root/'etc/apt/sources.list.d';source.mkdir(parents=True)
        self.source=source/'debian.sources';self.source.write_text('Types: deb\nURIs: http://deb.debian.org/debian\nSuites: trixie trixie-updates\nComponents: main\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n')
        key=self.root/'usr/share/keyrings/debian-archive-keyring.gpg';key.parent.mkdir(parents=True);key.write_bytes(b'SYNTHETIC KEY; APT COMMANDS NOT EXECUTED')
        config=self.root/'etc/mmdvm-dmr';config.mkdir();self.settings=config/'settings.json';self.settings.write_text('{"password":"SYNTHETIC SECRET"}')
        self.calls=[];self.simulation='Inst linux-image-test [1.0] (1.1 Debian:13/trixie [arm64])\n';self.failed=False
    def tearDown(self):self.temp.cleanup()
    def runner(self,args,**kwargs):
        self.calls.append(args)
        if args[0].endswith('dpkg-query') and args[2]=='-f=${binary:Package}\t${Version}\n':output=''.join(p['package']+'\t'+p['version']+'\n' for p in system.parse_changes(self.simulation))
        elif args[0].endswith('dpkg-query'):output='test\t1.0\tarm64\tii \n'
        elif '--simulate' in args:output=self.simulation
        elif '--no-download' in args and self.failed:raise subprocess.CalledProcessError(1,args,stderr='SYNTHETIC PRIVATE OUTPUT')
        else:output=''
        return subprocess.CompletedProcess(args,0,output,'')
    def test_review_then_pinned_install_preserves_configuration_without_distribution_upgrade(self):
        value=system.plan(self.root,runner=self.runner);self.assertEqual(value['packages'][0]['version'],'1.1');self.assertTrue(value['reboot_expected'])
        before=self.settings.read_bytes()
        result=system.install(self.root,value['plan_id'],runner=self.runner,capability_probe=capabilities)
        self.assertTrue(result['reboot_required']);self.assertEqual(self.settings.read_bytes(),before)
        install=next(c for c in self.calls if '--no-download' in c);self.assertIn('linux-image-test=1.1',install);self.assertIn('--no-remove',install)
        self.assertFalse(any('dist-upgrade' in c or 'full-upgrade' in c or 'rpi-update' in c for c in self.calls))
        self.assertEqual(system.read_job(self.root)['phase'],'succeeded')
    def test_wrong_suite_untrusted_source_removal_or_implicit_fixture_execution_is_rejected(self):
        original=self.source.read_text()
        for text in (original.replace('trixie','forky'),original.replace('trixie','stable'),original.replace('http://deb.debian.org/debian','https://unknown.invalid/repo'),original+'Trusted: yes\n'):
            self.source.write_text(text)
            with self.assertRaises(ValueError):system.plan(self.root,runner=self.runner)
            self.assertFalse(self.calls)
        self.source.write_text(original);self.simulation='Remv old-package [1.0]\n'
        with self.assertRaises(ValueError):system.plan(self.root,runner=self.runner)
        with self.assertRaises(ValueError):system.plan(self.root)
        self.assertFalse(any('--no-download' in c for c in self.calls))
    def test_official_debian_keyring_file_variants_and_major_release_guard(self):
        original=self.source.read_text()
        key=self.root/'usr/share/keyrings/debian-archive-keyring.pgp';key.write_bytes(b'SYNTHETIC PUBLIC KEY')
        self.source.write_text(original.replace('debian-archive-keyring.gpg','debian-archive-keyring.pgp'))
        self.assertEqual(system.validate_sources(self.root)['os_major'],'13')
        with self.assertRaises(ValueError):system.parse_changes('Inst base-files [13.8] (14.0 Debian:14/forky [arm64])\n')

    def test_netdata_flat_stable_source_requires_expected_suite_and_key(self):
        key=self.root/'usr/share/keyrings/netdata-archive-keyring.gpg';key.write_bytes(b'SYNTHETIC PUBLIC KEY')
        path=self.source.with_name('netdata.sources')
        text='Types: deb\nURIs: https://repository.netdata.cloud/repos/stable/debian/\nSuites: trixie/\nArchitectures: arm64\nSigned-By: /usr/share/keyrings/netdata-archive-keyring.gpg\n'
        path.write_text(text)
        self.assertEqual(system.validate_sources(self.root)['os_major'],'13')
        for invalid in (text.replace('/stable/','/edge/'),text.replace('trixie/','bookworm/'),text.replace('netdata-archive-keyring.gpg','debian-archive-keyring.gpg')):
            path.write_text(invalid)
            with self.assertRaises(ValueError):system.validate_sources(self.root)

    def test_expired_changed_dependency_plan_and_failure_require_attention(self):
        plan=system.plan(self.root,runner=self.runner)
        with patch('dmr_dashboard.system_updates.time.time',return_value=plan['expires_at']+1),self.assertRaises(ValueError):system.install(self.root,plan['plan_id'],runner=self.runner)
        self.simulation+='Inst surprise (2.0 Debian:13/trixie [arm64])\n'
        with self.assertRaises(ValueError):system.install(self.root,plan['plan_id'],runner=self.runner)
        self.assertFalse(any('--no-download' in c for c in self.calls));self.simulation=self.simulation.split('Inst surprise')[0]
        self.failed=True
        with self.assertRaises(subprocess.CalledProcessError):system.install(self.root,plan['plan_id'],runner=self.runner,capability_probe=capabilities)
        self.assertEqual(system.read_job(self.root)['phase'],'needs_attention');self.assertTrue(system.busy_or_dirty(self.root))
        self.failed=False;system.install(self.root,plan['plan_id'],runner=self.runner,capability_probe=capabilities)
        self.assertEqual(system.read_job(self.root)['phase'],'succeeded')

if __name__=='__main__':unittest.main()
