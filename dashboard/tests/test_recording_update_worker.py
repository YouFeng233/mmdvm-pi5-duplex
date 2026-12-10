"""Real signed file transactions and durable recording data; simulated systemd."""
import copy
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import subprocess
import unittest
from unittest.mock import patch
from dmr_dashboard import update_bundle as bundles
from dmr_dashboard.update_worker import (UpdateWorker,RecordingMaintenance,WorkerError,RECORDING,
    RECORDING_DEFINITIONS,RECORDING_INTERFACE)
from test_update_worker import SimulatedServices,PowerLoss

class RecordingServices(SimulatedServices):
    def __init__(self,root):
        super().__init__();self.root=root;self.values.update({RECORDING[0]:True,RECORDING[1]:False});self.preparations=0
    def _run(self,args):
        unit=args[1]
        if args[-1]=='--property=UnitFileState':return 'UnitFileState=enabled\n'
        action='serve' if unit==RECORDING[0] else 'prepare'
        post='' if action=='serve' else '{ argv[]=/usr/bin/systemctl --no-block start dmr-recording.service ; }'
        return ('FragmentPath='+str(self.root/'etc/systemd/system'/unit)+'\nDropInPaths=\nNeedDaemonReload=no\nUser='+
                ('dmr-recorder' if action=='serve' else '')+'\nExecStart={ argv[]=/usr/bin/python3 -B -m dmr_dashboard.recording_service '+action+' ; }\nExecStartPost='+post+'\n')
    def start(self,units):
        super().start(units)
        if RECORDING[1] in units:
            self.preparations+=1;self.values[RECORDING[1]]=False;self.values[RECORDING[0]]=True

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Linux/OpenSSL signed coordinator fixtures')
class RecordingWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_update_worker import UpdateWorkerTests
        UpdateWorkerTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        from test_update_worker import UpdateWorkerTests
        UpdateWorkerTests.setUp(self)
        for name,data in RECORDING_DEFINITIONS.items():
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        (self.tx.target/'recording-interface.json').write_text(json.dumps(RECORDING_INTERFACE))
        self.services=RecordingServices(self.root);self.original=copy.deepcopy(self.services.values)
        self.live={'ok':True,'ready':True,'active_writers':0,'queued_frames':0,'busy_io':False,'configuration_digest':'d'*64}
        self.recorder=RecordingMaintenance(self.root,self.services,probe=lambda:dict(self.live))
        self.worker=UpdateWorker(self.root,services=self.services,probe=lambda:{'ok':True,'configuration_lock_schema':1,
            'update_write_guard_schema':1,'remote_configuration_lock_schema':1,'remote_write_guard_schema':1},health=lambda _:True,recording=self.recorder)
        from dmr_dashboard.recording_store import RecordingStore
        from dmr_dashboard.recording_archive import ArchiveQueue
        from dmr_dashboard.recording_dmr import parse
        store=RecordingStore(self.root/'var/lib/dmr-recordings',self.root/'run/lock/dmr-recording-writes.lock',wall=lambda:1700000000,
            archive_required=True,archive_target={'directory':'/mnt/nas/dmr-recordings','source':'synthetic:/dmr'})
        for slot,direction in ((1,'RF'),(2,'NET')):
            frame=b'DMRD'+bytes([1])+int(1000001).to_bytes(3,'big')+int(9).to_bytes(3,'big')+bytes(4)+bytes([16|(128 if slot==2 else 0)])+int(1).to_bytes(4,'big')+bytes(35)
            h=store.start(parse(frame),direction,0);store.write(h,bytes([1,0])*480);store.finish(h,{'ended_reason':'ptt_release'})
        ArchiveQueue(store).discover();store.close()
        self.data=self.data_hashes()
        self.build_candidate()
    def tearDown(self):self.temp.cleanup()
    def data_hashes(self):return {str(p.relative_to(self.root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.root/'var/lib/dmr-recordings').rglob('*') if p.is_file()}
    def build_candidate(self,name='recording-bundle.zip',*,supported=True,machine=183):
        interface=self.source/'recording-interface.json'
        if supported:interface.write_text(json.dumps(RECORDING_INTERFACE))
        else:interface.unlink(missing_ok=True)
        for name_py in ('recording_service.py','recording_audio.py'):(self.source/name_py).write_text('# Synthetic non-executed application fixture\n')
        header=bytearray(64);header[:7]=b'\x7fELF\x02\x01\x01';struct.pack_into('<HHI',header,16,3,machine,1)
        folder=self.source/'vocoder';folder.mkdir(exist_ok=True);(folder/'libdmr-audio.so').write_bytes(header)
        (folder/'build-result.json').write_text(json.dumps({'schema':1,'abi':1,'architecture':'aarch64','native_abi_probe':True,'sha256':hashlib.sha256(header).hexdigest()}))
        archive=self.root/name;bundles.build_bundle(self.source,self.private,archive,'0.1.0-test',18)
        self.stage=bundles.stage_bundle(archive,self.root)['staged_id']
    def retained(self):
        self.assertEqual(self.data_hashes(),self.data)
        self.assertEqual(self.settings.read_bytes(),self.before);self.assertEqual(self.auth.read_bytes(),self.auth_before)
    def test_recording_unit_constants_match_installer_policy(self):
        from dmr_dashboard.recording_component import EXPECTED
        self.assertEqual(RECORDING_DEFINITIONS,EXPECTED)
    def test_install_stops_recorder_before_apps_and_restores_once_before_commit(self):
        def healthy(_):
            self.assertTrue(self.services.values[RECORDING[0]]);self.assertIsNotNone(self.recorder.pause_id());self.retained();return True
        self.worker.health=healthy;self.assertTrue(self.worker.install(self.stage)['installed'])
        self.assertEqual(self.services.values,self.original);self.assertEqual(self.services.preparations,1)
        self.assertEqual(self.services.commands[0],('stop',tuple(reversed(RECORDING))))
        self.retained();self.assertFalse(self.worker.job.exists());self.assertIsNone(self.recorder.pause_id())
    def test_stopped_component_is_not_unexpectedly_started(self):
        self.services.values[RECORDING[0]]=False
        self.assertTrue(self.worker.install(self.stage)['installed'])
        self.assertFalse(self.services.values[RECORDING[0]]);self.assertEqual(self.services.preparations,0);self.retained()
    def test_root_owned_sticky_system_lock_directory_supported(self):
        (self.root/'run/lock').chmod(0o1777)
        self.assertTrue(self.worker.install(self.stage)['installed']);self.assertIsNone(self.recorder.pause_id());self.retained()
    def test_nonsticky_writable_lock_directory_refused_without_stop(self):
        (self.root/'run/lock').chmod(0o777)
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.assertFalse(self.worker.job.exists());self.assertEqual(self.services.commands,[]);self.retained()
    def test_busy_status_rejects_before_job_or_service_changes(self):
        self.live['active_writers']=1
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.assertFalse(self.worker.job.exists());self.assertEqual(self.services.commands,[]);self.retained()
    def test_foreign_archive_shared_lock_rejects_without_forcing_stop(self):
        import fcntl
        fd=os.open(self.root/'run/lock/dmr-recording-writes.lock',os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
            with self.assertRaises(OSError):self.worker.install(self.stage)
        finally:os.close(fd)
        self.assertFalse(self.worker.job.exists());self.assertEqual(self.services.commands,[]);self.retained()
    def test_unsupported_candidate_or_wrong_elf_rejected_before_stop(self):
        for number,kwargs in enumerate(({'supported':False},{'machine':62})):
            self.build_candidate('invalid'+str(number)+'.zip',**kwargs)
            with self.assertRaises(WorkerError):self.worker.install(self.stage)
            self.assertFalse(self.worker.job.exists());self.assertEqual(self.services.commands,[]);self.retained()
    def test_unhealthy_candidate_rolls_back_with_queue_and_recording_restored(self):
        self.worker.health=lambda _:False
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.assertTrue((self.tx.target/'old.py').exists());self.assertEqual(self.services.values,self.original)
        self.assertFalse(self.worker.job.exists());self.retained()
    def test_process_loss_after_activation_recovers_durable_recording_state(self):
        activate=self.worker.tx.activate
        def crash(identifier):activate(identifier);raise PowerLoss()
        self.worker.tx.activate=crash
        with self.assertRaises(PowerLoss):self.worker.install(self.stage)
        journal=json.loads(self.worker.job.read_text());self.assertEqual(journal['recording']['configuration_digest'],'d'*64)
        fresh=UpdateWorker(self.root,services=self.services,recording=self.recorder)
        self.assertTrue(fresh.recover()['recovered']);self.assertTrue((self.tx.target/'old.py').exists())
        self.assertEqual(self.services.values,self.original);self.retained()
    def test_boot_recovery_preserves_enabled_policy_without_starting_before_sysinit(self):
        activate=self.worker.tx.activate
        def crash(identifier):activate(identifier);raise PowerLoss()
        self.worker.tx.activate=crash
        with self.assertRaises(PowerLoss):self.worker.install(self.stage)
        self.services.commands.clear()
        fresh=UpdateWorker(self.root,services=self.services,recording=self.recorder)
        self.assertTrue(fresh.recover(boot=True)['boot_service_policy']);self.assertFalse(self.services.values[RECORDING[0]])
        self.assertFalse(any(command=='start' for command,_ in self.services.commands));self.retained()
    def test_unknown_unit_or_boolean_interface_schema_rejected(self):
        p=self.root/'etc/systemd/system/dmr-recording.service';original=p.read_bytes();p.write_bytes(b'foreign')
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        p.write_bytes(original)
        (self.tx.target/'recording-interface.json').write_text(json.dumps({**RECORDING_INTERFACE,'schema':True}))
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.assertEqual(self.services.commands,[]);self.retained()
    def test_configuration_digest_mismatch_cannot_report_restored(self):
        state=self.recorder.snapshot();self.live['configuration_digest']='e'*64
        self.assertFalse(self.recorder.healthy(state))
    def test_loss_after_job_removal_clears_only_pause_with_completed_result(self):
        def crash(_):raise PowerLoss()
        self.recorder.unpause=crash
        with self.assertRaises(PowerLoss):self.worker.install(self.stage)
        self.assertFalse(self.worker.job.exists());self.assertIsNotNone(self.recorder.pause_id())
        fresh_recorder=RecordingMaintenance(self.root,self.services,probe=lambda:dict(self.live))
        fresh=UpdateWorker(self.root,services=self.services,recording=fresh_recorder)
        self.assertTrue(fresh.recover()['recording_pause_cleared']);self.assertIsNone(fresh_recorder.pause_id());self.retained()
    def test_unproved_or_foreign_pause_is_never_removed(self):
        identifier='a'*32;self.recorder.pause(identifier)
        result=self.worker.base/'last-result.json';result.write_text(json.dumps({'schema':1,'ok':True,'installed':True,'maintenance_id':'b'*32}))
        with self.assertRaises(WorkerError):self.worker.recover()
        self.assertEqual(self.recorder.pause_id(),identifier);self.assertEqual(self.services.commands,[]);self.retained()
    def test_legacy_job_cannot_silently_omit_existing_recorder(self):
        activate=self.worker.tx.activate
        def crash(identifier):activate(identifier);raise PowerLoss()
        self.worker.tx.activate=crash
        with self.assertRaises(PowerLoss):self.worker.install(self.stage)
        journal=json.loads(self.worker.job.read_text());journal.pop('recording');self.worker.job.write_text(json.dumps(journal))
        fresh=UpdateWorker(self.root,services=self.services,recording=self.recorder)
        with self.assertRaises(WorkerError):fresh.recover()
        self.retained()


    def test_unknown_status_is_not_a_checked_busy_retry(self):
        from dmr_dashboard.update_worker import RecordingBusy
        original=dict(self.live)
        for key,value in (('ready',False),('active_writers',False),('active_writers',-1),('queued_frames',-1),('busy_io',None)):
            self.live={**original,key:value}
            with self.assertRaises(WorkerError) as refused:self.worker.install(self.stage)
            self.assertNotIsInstance(refused.exception,RecordingBusy)
            self.assertFalse(self.worker.job.exists());self.assertEqual(self.services.commands,[])

@unittest.skipUnless(sys.platform=='linux','Linux local maintenance protocol')
class RecordingMaintenanceProtocolTests(unittest.TestCase):
    def test_verified_factory_runtime_advertises_recording_support_and_detects_tampering(self):
        import importlib.util,tempfile
        from dmr_dashboard.recording_component import maintenance_ready
        project=Path(__file__).resolve().parents[2]
        spec=importlib.util.spec_from_file_location('recording_factory_runtime',project/'scripts/install-update-runtime.py')
        installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'DMR_IMAGE_BUILD':'1'}):
            root=Path(directory);meta=installer.install(root,project/'dashboard/dmr_dashboard',project/'deploy')
            self.assertEqual(meta['recording_maintenance_schema'],1);self.assertTrue(maintenance_ready(root))
            worker=root/'usr/lib/dmr-updater/dmr_dashboard/update_worker.py';worker.write_bytes(worker.read_bytes()+b'# changed')
            self.assertFalse(maintenance_ready(root))
    def test_legacy_worker_base_capability_refuses_installed_recorder_without_compatible_runtime(self):
        import tempfile
        from dmr_dashboard.control import Controller
        from dmr_dashboard.update_worker import coordinated
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);control=Controller(root/'etc/mmdvm-dmr',dry_run=True)
            self.assertTrue(coordinated(control.execute({'operation':'maintenance_capabilities'})))
            for name,data in RECORDING_DEFINITIONS.items():
                p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            value=control.execute({'operation':'maintenance_capabilities'})
            self.assertEqual(value['update_write_guard_schema'],0);self.assertFalse(coordinated(value))
    def rpc(self,*,rights=False,wrong_uid=False):
        import array,socket,tempfile,threading,types
        from dmr_dashboard.update_worker import recording_status
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);path=root/'run/dmr-recording/service.sock';path.parent.mkdir(parents=True)
            server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);server.bind(str(path));server.listen(1)
            errors=[]
            def handle():
                try:
                    with server.accept()[0] as peer:
                        data=b''
                        while True:
                            part=peer.recv(8192)
                            if not part:break
                            data+=part
                        if not data:return
                        self.assertEqual(json.loads(data),{'operation':'status','filters':{}})
                        body=b'{"ok":true,"ready":true}\n'
                        if rights:
                            with open('/dev/null','rb') as f:peer.sendmsg([body],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[f.fileno()]))])
                        else:peer.sendall(body)
                except Exception as error:errors.append(error)
                finally:server.close()
            thread=threading.Thread(target=handle);thread.start()
            try:
                expected=os.geteuid()+1 if wrong_uid else os.geteuid()
                with patch('pwd.getpwnam',return_value=types.SimpleNamespace(pw_uid=expected)):
                    if rights or wrong_uid:
                        with self.assertRaises(WorkerError):recording_status(root)
                    else:self.assertTrue(recording_status(root)['ready'])
            finally:thread.join(timeout=5)
            self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
    def test_actual_unix_status_checks_peer_and_fixed_request(self):self.rpc()
    def test_wrong_unix_peer_is_rejected(self):self.rpc(wrong_uid=True)
    def test_unexpected_descriptor_is_rejected_without_leaking_fd(self):
        before=len(os.listdir('/proc/self/fd'));self.rpc(rights=True)
        self.assertEqual(len(os.listdir('/proc/self/fd')),before)

class MaintenanceCLIStatusTests(unittest.TestCase):
    def test_checked_busy_exit_is_distinct_and_does_not_echo_lock_path(self):
        import contextlib,io
        from unittest.mock import Mock
        from dmr_dashboard import update_worker
        from dmr_dashboard.maintenance import MaintenanceBusy
        for error in (MaintenanceBusy('/private/SECRET-path'),update_worker.RecordingBusy('PRIVATE diagnostic')):
            worker=Mock();worker.install.side_effect=error;stderr=io.StringIO()
            with (patch.object(sys,'argv',['dmr-app-update','install','a'*32]),
                  patch.object(update_worker,'UpdateWorker',return_value=worker),contextlib.redirect_stderr(stderr)):
                with self.assertRaises(SystemExit) as stopped:update_worker.main()
            self.assertEqual(stopped.exception.code,75)
            self.assertIn('temporarily busy',stderr.getvalue())
            self.assertNotIn('PRIVATE',stderr.getvalue());self.assertNotIn('SECRET',stderr.getvalue())
