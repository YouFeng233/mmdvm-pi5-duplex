"""Durable system-update/recorder coordination; real files, simulated APT/systemd."""
import hashlib,json,os,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
from dmr_dashboard import system_updates as system
from dmr_dashboard.recording_config import require_system_ready
from dmr_dashboard.update_worker import RecordingMaintenance,RECORDING,RECORDING_DEFINITIONS,RECORDING_INTERFACE,RecordingBusy
import test_update_center as center
import test_recording_update_worker as app
from test_update_worker import capabilities,PowerLoss

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'Linux root-owned maintenance fence fixtures')
class RecordingSystemTests(unittest.TestCase):
    def setUp(self):
        center.SystemMaintenanceTests.setUp(self)
        for name,data in RECORDING_DEFINITIONS.items():
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        folder=self.root/'opt/dmr-dashboard/dmr_dashboard';folder.mkdir(parents=True)
        (folder/'recording-interface.json').write_text(json.dumps(RECORDING_INTERFACE))
        (folder/'recording-system-interface.json').write_text(json.dumps(system.SYSTEM_INTERFACE))
        self.services=app.RecordingServices(self.root)
        self.live={'ok':True,'ready':True,'active_writers':0,'queued_frames':0,'busy_io':False,'configuration_digest':'d'*64}
        self.rec=RecordingMaintenance(self.root,self.services,probe=lambda:dict(self.live))
        self.writes=0;self.write_hook=lambda:None;self.wrong_version=False
        self.recordings=self.root/'var/lib/dmr-recordings'
        from dmr_dashboard.recording_store import RecordingStore
        from dmr_dashboard.recording_archive import ArchiveQueue
        from dmr_dashboard.recording_dmr import parse
        store=RecordingStore(self.recordings,self.root/'run/lock/dmr-recording-writes.lock',wall=lambda:1700000000,archive_required=True,archive_target={'directory':'/mnt/nas/dmr-recordings','source':'synthetic:/dmr'})
        for slot,direction in ((1,'RF'),(2,'NET')):
            raw=b'DMRD'+bytes([1])+int(1000001).to_bytes(3,'big')+int(9).to_bytes(3,'big')+bytes(4)+bytes([16|(128 if slot==2 else 0)])+int(1).to_bytes(4,'big')+bytes(35)
            h=store.start(parse(raw),direction,0);store.write(h,bytes([1,0])*480);store.finish(h,{'ended_reason':'ptt_release'})
        ArchiveQueue(store).discover();store.close();self.data=self.hashes()
        self.plan=system.plan(self.root,runner=self.runner);self.identifier=self.plan['plan_id']
    def tearDown(self):center.SystemMaintenanceTests.tearDown(self)
    def hashes(self):return {str(p.relative_to(self.recordings)):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.recordings.rglob('*') if p.is_file()}
    def coordinator(self):return system.SystemRecording(self.root,services=self.services,recording=self.rec)
    def runner(self,args,**kwargs):
        if '--no-download' in args:
            self.writes+=1
            self.assertFalse(any(self.services.state(u) for u in RECORDING))
            self.assertEqual(self.coordinator().blocked_id(),self.identifier)
            self.assertEqual(self.rec.pause_id(),self.identifier)
            with self.assertRaisesRegex(ValueError,'系统软件维护尚未完成'):require_system_ready(self.root)
            self.write_hook()
        if self.wrong_version and args[0].endswith('dpkg-query') and args[2]=='-f=${binary:Package}\t${Version}\n':return subprocess.CompletedProcess(args,0,'linux-image-test\t0.0\n','')
        return center.SystemMaintenanceTests.runner(self,args,**kwargs)
    def install(self):return system.install(self.root,self.identifier,runner=self.runner,capability_probe=capabilities,services=self.services,recording=self.rec)
    def retained(self):
        self.assertEqual(self.hashes(),self.data)
        self.assertTrue(all(set(units)<=set(RECORDING) for _,units in self.services.commands))
    def test_success_pauses_only_recorder_and_preserves_pending_wav_json_queue(self):
        result=self.install();self.assertTrue(result['updated']);self.assertEqual(self.writes,1)
        job=system.read_job(self.root);self.assertEqual(job['schema'],2);self.assertEqual(job['phase'],'succeeded');self.assertTrue(job['packages_complete'] and job['recording_restored'])
        self.assertTrue(self.services.state(RECORDING[0]));self.assertFalse(self.services.state(RECORDING[1]));self.assertIsNone(self.rec.pause_id());self.assertIsNone(self.coordinator().blocked_id());require_system_ready(self.root);self.retained()
    def test_busy_capture_queue_or_archive_returns_to_reviewed_plan_without_stop_or_backup(self):
        for key,value in (('active_writers',1),('queued_frames',2),('busy_io',True)):
            with self.subTest(key=key):
                self.live[key]=value
                with self.assertRaises(RecordingBusy):self.install()
                self.live[key]=False if key=='busy_io' else 0
                self.assertEqual(system.read_job(self.root)['phase'],'planned');self.assertEqual(self.writes,0);self.assertEqual(self.services.commands,[])
                self.assertFalse((self.root/'var/backups/dmr-updates').exists());self.assertIsNone(self.coordinator().blocked_id());self.retained()
    def test_package_failure_keeps_persistent_fence_and_original_state_for_explicit_resume(self):
        self.failed=True
        with self.assertRaises(subprocess.CalledProcessError):self.install()
        job=system.read_job(self.root);self.assertEqual(job['phase'],'needs_attention');self.assertFalse(job['packages_complete']);self.assertTrue(job['recording']['active'])
        self.assertEqual(self.coordinator().blocked_id(),self.identifier);self.assertFalse(self.services.state(RECORDING[0]));self.retained()
        self.failed=False;self.assertTrue(self.install()['updated']);self.retained()
    def test_loss_after_package_commit_restores_recorder_without_replaying_package_install(self):
        original=system._save;once=[False]
        def crash(root,identifier,phase,*a,**k):
            original(root,identifier,phase,*a,**k)
            if phase=='installing' and k.get('maintenance',{}).get('packages_complete') and not once[0]:once[0]=True;raise PowerLoss()
        with patch.object(system,'_save',side_effect=crash),self.assertRaises(PowerLoss):self.install()
        self.assertTrue(system.read_job(self.root)['packages_complete']);count=self.writes;self.install();self.assertEqual(self.writes,count);self.retained()
    def test_completed_package_phase_before_boot_does_not_request_another_reboot(self):
        boot=self.root/'proc/sys/kernel/random/boot_id';boot.parent.mkdir(parents=True,exist_ok=True);boot.write_text('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
        original=system._save;once=[False]
        def crash(root,identifier,phase,*a,**k):
            original(root,identifier,phase,*a,**k)
            if phase=='installing' and k.get('maintenance',{}).get('packages_complete') and not once[0]:once[0]=True;raise PowerLoss()
        with patch.object(system,'_save',side_effect=crash),self.assertRaises(PowerLoss):self.install()
        count=self.writes;boot.write_text('bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb')
        self.assertFalse(self.install()['reboot_required']);self.assertEqual(self.writes,count);self.retained()
    def test_restore_failure_refences_and_retry_does_not_reinstall_verified_packages(self):
        self.services.fail_start_once=True
        with self.assertRaises(ValueError):self.install()
        job=system.read_job(self.root);self.assertTrue(job['packages_complete']);self.assertFalse(job['recording_restored']);self.assertEqual(job['phase'],'needs_attention');self.assertEqual(self.coordinator().blocked_id(),self.identifier)
        count=self.writes;self.install();self.assertEqual(self.writes,count);self.retained()
    def test_runtime_run_loss_does_not_clear_durable_startup_block(self):
        self.failed=True
        with self.assertRaises(subprocess.CalledProcessError):self.install()
        # /run is volatile; deleting only this test's own volatile pause models
        # its loss. The distinct private durable job and fence are unchanged.
        self.rec.unpause(self.identifier)
        with self.assertRaises(ValueError):require_system_ready(self.root)
        self.failed=False;self.install();require_system_ready(self.root);self.retained()
    def test_original_inactive_recorder_is_never_started(self):
        self.services.values[RECORDING[0]]=False;self.install()
        self.assertFalse(self.services.state(RECORDING[0]));self.assertEqual(self.services.preparations,0);self.retained()
    def test_missing_application_fence_capability_rejected_before_apt_write_or_stop(self):
        (self.root/'opt/dmr-dashboard/dmr_dashboard/recording-system-interface.json').unlink()
        with self.assertRaisesRegex(ValueError,'持久系统维护'):self.install()
        self.assertEqual(self.writes,0);self.assertEqual(self.services.commands,[]);self.retained()
    def test_completed_empty_plan_is_idempotent_without_stopping_recording(self):
        self.simulation='';self.plan=system.plan(self.root,runner=self.runner);self.identifier=self.plan['plan_id']
        self.assertFalse(self.install()['updated']);self.assertFalse(self.install()['updated'])
        self.assertEqual(self.writes,0);self.assertEqual(self.services.commands,[]);self.retained()
    def test_package_arch_alias_duplicates_rejected_before_recording_or_package_writes(self):
        self.simulation='Inst duplicate [1] (2 Debian:13/trixie [arm64])\nInst duplicate:arm64 [1] (2 Debian:13/trixie [arm64])\n'
        with self.assertRaises(ValueError):system.plan(self.root,runner=self.runner)
        self.assertEqual(self.writes,0);self.assertEqual(self.services.commands,[]);self.retained()
    def test_wrong_installed_version_does_not_unblock_recording(self):
        self.wrong_version=True
        with self.assertRaisesRegex(ValueError,'已确认计划'):self.install()
        self.assertFalse(system.read_job(self.root)['packages_complete']);self.assertEqual(self.coordinator().blocked_id(),self.identifier);self.assertFalse(self.services.state(RECORDING[0]));self.retained()
    def test_different_job_cannot_remove_or_reassign_fence(self):
        self.coordinator().block('a'*32);before=(self.root/system.SYSTEM_FENCE).read_bytes()
        with self.assertRaises(ValueError):self.install()
        with self.assertRaises(ValueError):self.coordinator().unblock(self.identifier)
        self.assertEqual((self.root/system.SYSTEM_FENCE).read_bytes(),before);self.assertEqual(self.writes,0);self.retained()
    def test_legacy_interrupted_job_with_installed_recorder_is_not_guessed(self):
        system._save(self.root,self.identifier,'needs_attention')
        with self.assertRaisesRegex(ValueError,'原始录音状态'):self.install()
        self.assertEqual(self.writes,0);self.assertEqual(self.services.commands,[]);self.retained()
    def test_terminal_success_cleanup_can_be_recovered_by_either_updater(self):
        original=self.rec.unpause
        def fail(_):raise PowerLoss()
        with patch.object(self.rec,'unpause',side_effect=fail),self.assertRaises(PowerLoss):self.install()
        self.assertEqual(system.read_job(self.root)['phase'],'succeeded');count=self.writes
        self.assertTrue(self.rec.clear_completed_pause(self.root/'var/lib/dmr-updates'));self.assertIsNone(self.rec.pause_id())
        self.install();self.assertEqual(self.writes,count);self.retained()
    def test_unsafe_fence_path_blocks_only_recorder_without_changing_recordings(self):
        path=self.root/'var/lib/dmr-recording-maintenance';path.symlink_to(self.recordings,target_is_directory=True)
        with self.assertRaises(ValueError):require_system_ready(self.root)
        with self.assertRaises(ValueError):self.install()
        self.assertEqual(self.writes,0);self.retained()

    def child(self,code):
        self.root.chmod(0o755)
        for name in ('var','var/lib'):(self.root/name).chmod(0o755)
        source=str(Path(system.__file__).resolve().parents[1])
        return subprocess.run([sys.executable,'-I','-B','-c','import sys;sys.path.insert(0,'+repr(source)+');'+code,str(self.root)],capture_output=True,text=True,timeout=10,user=65534,group=65534,extra_groups=(),cwd='/tmp',env={**os.environ,'DMR_RECORDING_TEST_ROOT':'1'})
    def test_nonroot_startup_guard_observes_private_fence_without_reading_its_contents(self):
        code="from pathlib import Path;from dmr_dashboard.recording_config import require_system_ready;require_system_ready(Path(sys.argv[1]));print('startup-permitted')"
        self.assertEqual(self.child(code).returncode,0)
        self.coordinator().block(self.identifier)
        denied=self.child("from pathlib import Path;p=Path(sys.argv[1])/'var/lib/dmr-recording-maintenance/system.json';p.read_bytes()")
        self.assertNotEqual(denied.returncode,0);self.assertIn('PermissionError',denied.stderr)
        blocked=self.child(code);self.assertNotEqual(blocked.returncode,0);self.assertIn('系统软件维护尚未完成',blocked.stderr);self.retained()
    def test_nonroot_serve_refuses_before_catalog_or_decoder_initialization(self):
        self.coordinator().block(self.identifier)
        result=self.child("from dmr_dashboard.recording_service import main;sys.argv=['recording-service','serve','--root',sys.argv[1]];main()")
        self.assertNotEqual(result.returncode,0);self.assertIn('系统软件维护尚未完成',result.stderr);self.assertNotIn('Catalog(',result.stderr);self.retained()
    def test_capability_schema_rejects_boolean_or_unknown_fields(self):
        path=self.root/'opt/dmr-dashboard/dmr_dashboard/recording-system-interface.json'
        for value in ({'schema':True,'persistent_system_fence_schema':1},{'schema':1,'persistent_system_fence_schema':True},{'schema':1,'persistent_system_fence_schema':1,'extra':1}):
            path.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError,'持久系统维护'):self.install()
        self.assertEqual(self.writes,0);self.assertEqual(self.services.commands,[])
    def test_cli_busy_exit_is_retryable_and_does_not_expose_private_errors(self):
        with patch.object(sys,'argv',['system-update','plan']),patch.object(system,'plan',side_effect=RecordingBusy('SYNTHETIC PRIVATE DETAIL')),self.assertRaises(SystemExit) as result:
            system.main()
        self.assertEqual(result.exception.code,75)

if __name__=='__main__':unittest.main()
