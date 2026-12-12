"""Coordinator integration with real signed files and simulated services only."""
import copy
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import unittest
from unittest.mock import patch
from dmr_dashboard.update_worker import UpdateWorker, WorkerError, SystemdServices, APPS, TIMER, BACKGROUND, MANAGED

class PowerLoss(BaseException):pass

def capabilities():
    return {'ok':True,'configuration_lock_schema':1,'update_write_guard_schema':1,
            'remote_configuration_lock_schema':1,'remote_write_guard_schema':1,
            'application_version':'0.1.0-baseline'}

class SimulatedServices:
    def __init__(self):
        self.values={unit:unit!=APPS[2] for unit in MANAGED}
        self.values.update({unit:False for unit in BACKGROUND});self.commands=[]
        self.fail_start_once=False;self.fail_stop=False
    def state(self,unit):return self.values[unit]
    def stop(self,units):
        self.commands.append(('stop',tuple(units)))
        if self.fail_stop:raise WorkerError('SYNTHETIC STOP FAILURE')
        for unit in units:self.values[unit]=False
    def start(self,units):
        self.commands.append(('start',tuple(units)))
        if self.fail_start_once:self.fail_start_once=False;raise WorkerError('SYNTHETIC START FAILURE')
        for unit in units:self.values[unit]=True
    def quiescent(self):return not any(self.values[unit] for unit in (*APPS,*BACKGROUND))

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Linux signed maintenance fixtures')
class UpdateWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_app_transaction import ApplicationTransactionTests
        ApplicationTransactionTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        from test_app_transaction import ApplicationTransactionTests
        ApplicationTransactionTests.setUp(self)
        self.services=SimulatedServices();self.original=copy.deepcopy(self.services.values)
        directory=self.root/'var/lib/dmr-dashboard';directory.mkdir(parents=True)
        self.auth=directory/'auth.sqlite'
        with closing(sqlite3.connect(self.auth)) as db:
            db.execute('CREATE TABLE accounts(value TEXT)');db.execute('INSERT INTO accounts VALUES (?)',('SYNTHETIC-ACCOUNT',));db.commit()
        self.auth_before=self.auth.read_bytes()
        self.worker=UpdateWorker(self.root,services=self.services,probe=capabilities,health=lambda version:True)
    def tearDown(self):self.temp.cleanup()
    def retained(self):
        self.assertEqual(self.settings.read_bytes(),self.before)
        self.assertEqual(self.auth.read_bytes(),self.auth_before)
    def restored(self):
        self.assertTrue((self.tx.target/'old.py').exists());self.retained()
        self.assertEqual(self.services.values,self.original)
    def test_install_stops_apps_snapshots_checks_health_and_restores_timer(self):
        def healthy(version):
            self.assertEqual(version,'0.1.0-test');self.assertTrue(self.worker.job.exists())
            self.assertFalse(self.services.state(TIMER));self.assertFalse(self.services.state(APPS[2]))
            self.assertTrue((self.tx.target/'server.py').exists());return True
        self.worker.health=healthy;result=self.worker.install(self.stage)
        self.assertTrue(result['installed']);self.assertFalse(self.worker.job.exists())
        self.assertEqual(self.services.values,self.original);self.retained()
        self.assertEqual(json.loads((self.tx.base/'state.json').read_text())['highest_sequence'],18)
    def test_sip_call_and_concurrent_arm_block_before_service_stop(self):
        import fcntl
        from dmr_dashboard.update_worker import sip_idle
        runtime = self.root/"run/dmr-sip-line"
        runtime.mkdir(parents=True)
        for state in ("in-call","armed","arming","invalid"):
            (runtime/"state").write_text(state)
            with self.assertRaisesRegex(WorkerError,"SIP"):
                self.worker.install(self.stage)
        (runtime/"state").write_text("standby")
        fd = os.open(runtime,os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(fd,fcntl.LOCK_SH)
            with self.assertRaisesRegex(WorkerError,"SIP"):
                self.worker.install(self.stage)
            fcntl.flock(fd,fcntl.LOCK_UN)
            with sip_idle(self.root):
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
            fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
        finally:
            os.close(fd)
        self.assertFalse(self.services.commands or self.worker.job.exists())

    def test_unhealthy_candidate_rolls_back_with_accounts_retained(self):
        self.worker.health=lambda version:False
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.restored();self.assertFalse(self.worker.job.exists());self.assertFalse(self.tx.pending.exists())
    def test_failure_starting_candidate_restores_original_running_services(self):
        self.services.fail_start_once=True
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.restored();self.assertFalse(self.worker.job.exists())
    def test_crash_after_stopping_before_snapshot_is_recoverable(self):
        with patch('dmr_dashboard.update_worker.create_snapshot',side_effect=PowerLoss()):
            with self.assertRaises(PowerLoss):self.worker.install(self.stage)
        self.assertTrue(self.worker.job.exists());self.assertTrue(self.services.quiescent())
        self.worker.recover();self.restored()
    def test_crash_after_prepare_before_job_transaction_id_is_saved(self):
        save=self.worker._save
        def crash(record):
            if record['transaction_id'] is not None:raise PowerLoss()
            save(record)
        with patch.object(self.worker,'_save',side_effect=crash):
            with self.assertRaises(PowerLoss):self.worker.install(self.stage)
        self.assertIsNone(json.loads(self.worker.job.read_text())['transaction_id'])
        self.assertTrue(self.tx.pending.exists());self.worker.recover();self.restored()
    def interrupted_activation(self):
        activate=self.worker.tx.activate
        def crash(identifier):activate(identifier);raise PowerLoss()
        with patch.object(self.worker.tx,'activate',side_effect=crash):
            with self.assertRaises(PowerLoss):self.worker.install(self.stage)
    def test_crash_after_activation_restores_old_program_and_service_state(self):
        self.interrupted_activation();self.worker.recover();self.restored()
    def test_crash_after_committed_program_keeps_new_program(self):
        with patch.object(self.worker,'_finish',side_effect=PowerLoss()):
            with self.assertRaises(PowerLoss):self.worker.install(self.stage)
        self.assertFalse(self.tx.pending.exists());self.assertTrue(self.worker.job.exists())
        result=self.worker.recover();self.assertTrue(result['kept_committed_program'])
        self.assertTrue((self.tx.target/'server.py').exists());self.retained()
        self.assertEqual(self.services.values,self.original)
    def test_committed_program_corruption_refuses_recovery_and_keeps_journal(self):
        with patch.object(self.worker,'_finish',side_effect=PowerLoss()):
            with self.assertRaises(PowerLoss):self.worker.install(self.stage)
        (self.tx.target/'server.py').write_text('CORRUPTED SOURCE')
        with self.assertRaises(ValueError):self.worker.recover()
        self.assertTrue(self.worker.job.exists())
        self.assertEqual(json.loads((self.tx.base/'state.json').read_text())['highest_sequence'],18)

    def test_boot_recovery_repairs_files_without_starting_units(self):
        self.interrupted_activation();self.services.commands.clear()
        result=self.worker.recover(boot=True)
        self.assertTrue(result['boot_service_policy']);self.assertFalse(self.services.commands)
        self.assertTrue((self.tx.target/'old.py').exists());self.assertTrue(self.services.quiescent());self.retained()
    def test_boot_recovery_refuses_running_processes(self):
        self.interrupted_activation();self.services.values[APPS[0]]=True
        with self.assertRaises(WorkerError):self.worker.recover(boot=True)
        self.assertTrue(self.worker.job.exists());self.assertTrue(self.tx.pending.exists())
    def test_background_work_and_old_capabilities_refuse_before_stopping(self):
        self.services.values[BACKGROUND[0]]=True
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.services.values[BACKGROUND[0]]=False;self.worker.probe=lambda:{'ok':True,'configuration_lock_schema':1}
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.assertFalse(self.services.commands);self.assertFalse(self.worker.job.exists())
    def test_corrupt_job_is_not_used_for_service_commands(self):
        self.worker.job.write_text('{"schema":1,"original":{"arbitrary.service":true}}')
        with self.assertRaises(ValueError):self.worker.recover()
        self.assertFalse(self.services.commands);self.assertTrue(self.worker.job.exists())
    def test_failed_recovery_keeps_durable_job_for_retry(self):
        self.interrupted_activation();self.services.fail_stop=True
        with self.assertRaises(WorkerError):self.worker.recover()
        self.assertTrue(self.worker.job.exists());self.assertTrue(self.tx.pending.exists())
        self.services.fail_stop=False;self.worker.recover();self.restored()
    def test_frozen_worker_installs_without_replaceable_application_imports(self):
        import inspect,sys,tempfile
        project=Path(__file__).resolve().parents[2]
        installer=FrozenRuntimeTests.installer(self)
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'DMR_IMAGE_BUILD':'1'}):
            factory=Path(directory);installer.install(factory,project/'dashboard/dmr_dashboard',project/'deploy')
            frozen=factory/'usr/lib/dmr-updater'
            code="import sys;sys.path.insert(0,"+repr(str(frozen))+")\nfrom pathlib import Path\nfrom dmr_dashboard.update_worker import *\n"
            code+=inspect.getsource(SimulatedServices)
            code+="\nworker=UpdateWorker(Path("+repr(str(self.root))+"),services=SimulatedServices(),probe=lambda:"+repr(capabilities())+",health=lambda version:version=='0.1.0-test')\n"
            code+="assert worker.install("+repr(self.stage)+")[\"installed\"] is True\n"
            code+="assert 'dmr_dashboard.control' not in sys.modules and 'dmr_dashboard.remote' not in sys.modules\n"
            result=subprocess.run([sys.executable,'-I','-B','-c',code],capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            self.retained();self.assertTrue((self.tx.target/'server.py').exists())

    def test_worker_waits_for_submitting_controller_to_release_its_locks(self):
        import inspect,select,sys,time
        from dmr_dashboard.maintenance import configuration_write
        source=Path(__file__).resolve().parents[1]
        code="import sys;sys.path.insert(0,"+repr(str(source))+")\nfrom pathlib import Path\nfrom dmr_dashboard.update_worker import *\n"
        code+=inspect.getsource(SimulatedServices)
        code+="\nworker=UpdateWorker(Path("+repr(str(self.root))+"),services=SimulatedServices(),probe=lambda:"+repr(capabilities())+",health=lambda version:True)\nprint('ATTEMPT',flush=True)\n"
        code+="assert worker.install("+repr(self.stage)+")[\"installed\"] is True\n"
        process=None
        try:
            with configuration_write(self.root):
                process=subprocess.Popen([sys.executable,'-I','-B','-c',code],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                self.assertTrue(select.select([process.stdout],[],[],5)[0])
                self.assertEqual(process.stdout.readline().strip(),'ATTEMPT')
                time.sleep(0.35)
                self.assertIsNone(process.poll())
        finally:
            if process:
                try:output,error=process.communicate(timeout=15)
                except subprocess.TimeoutExpired:process.kill();output,error=process.communicate();raise
        self.assertEqual(process.returncode,0,error);self.retained()
        self.assertTrue((self.tx.target/'server.py').exists())

    def test_unavailable_reference_backend_refuses_before_stopping_services(self):
        def unavailable():raise WorkerError('SYSTEM BUS UNAVAILABLE')
        self.services.preflight=unavailable
        with self.assertRaises(WorkerError):self.worker.install(self.stage)
        self.assertFalse(self.worker.job.exists());self.assertEqual(self.services.commands,[]);self.retained()

    def test_real_service_backend_is_unavailable_for_fixture_roots(self):
        with self.assertRaises(WorkerError):UpdateWorker(self.root)

class SystemdServiceValidationTests(unittest.TestCase):
    @staticmethod
    def backend(run):
        from contextlib import nullcontext
        return SystemdServices(run,referencer=lambda units:nullcontext())

    def test_failed_service_without_processes_is_quiescent(self):
        def failed(args,**kwargs):
            return subprocess.CompletedProcess(args,0,'LoadState=loaded\nActiveState=failed\nSubState=failed\nMainPID=0\nControlPID=0\nKillMode=control-group\n')
        self.assertTrue(SystemdServices(failed).quiescent())
        def still_running(args,**kwargs):
            result=failed(args,**kwargs);result.stdout=result.stdout.replace('MainPID=0','MainPID=12');return result
        with self.assertRaises(WorkerError):SystemdServices(still_running).state(APPS[0])

    def test_start_clears_restart_limit_for_only_allowlisted_units(self):
        calls=[]
        def run(args,**kwargs):calls.append(args);return subprocess.CompletedProcess(args,0,'')
        services=self.backend(run);services.start((APPS[0],))
        self.assertEqual(calls,[['/usr/bin/systemctl','reset-failed',APPS[0]],['/usr/bin/systemctl','start',APPS[0]]])
        with self.assertRaises(WorkerError):services.start(('untrusted.service',))
        self.assertEqual(len(calls),2)

    def test_inactive_oneshot_stays_referenced_until_start_completes(self):
        from contextlib import contextmanager
        from dmr_dashboard.update_worker import RECORDING
        calls=[];held=False
        @contextmanager
        def reference(units):
            nonlocal held
            self.assertEqual(units,(RECORDING[1],RECORDING[0]));held=True
            try:yield
            finally:held=False
        def run(args,**kwargs):
            calls.append(args)
            if not held:raise subprocess.CalledProcessError(1,args,stderr='Unit not loaded')
            return subprocess.CompletedProcess(args,0,'')
        SystemdServices(run,referencer=reference).start((RECORDING[1],))
        self.assertEqual([c[1] for c in calls],['reset-failed','start']);self.assertFalse(held)

    def test_preparer_can_queue_recorder_after_its_boot_restart_limit(self):
        from dmr_dashboard.update_worker import RECORDING
        limited=set(RECORDING);calls=[]
        def run(args,**kwargs):
            calls.append(args)
            if args[1]=='reset-failed':limited.difference_update(args[2:])
            if args[1]=='start' and RECORDING[1] in args[2:] and RECORDING[0] in limited:
                raise subprocess.CalledProcessError(1,args,stderr='Child start limit reached')
            return subprocess.CompletedProcess(args,0,'')
        self.backend(run).start((RECORDING[1],))
        self.assertFalse(limited)
        self.assertEqual(calls[-1],['/usr/bin/systemctl','start',RECORDING[1]])
    def test_inactive_start_counter_is_cleared_before_first_start(self):
        limited=True;calls=[]
        def run(args,**kwargs):
            nonlocal limited
            calls.append(args)
            if args[1]=='reset-failed':limited=False
            if args[1]=='start' and limited:raise subprocess.CalledProcessError(1,args)
            return subprocess.CompletedProcess(args,0,'')
        self.backend(run).start((APPS[0],))
        self.assertEqual([c[1] for c in calls],['reset-failed','start']);self.assertFalse(limited)

    def test_arbitrary_start_failure_releases_references_without_retry(self):
        from contextlib import contextmanager
        calls=[];released=[]
        @contextmanager
        def reference(units):
            try:yield
            finally:released.append(units)
        def run(args,**kwargs):
            calls.append(args)
            if args[1]=='start':raise subprocess.CalledProcessError(1,args)
            return subprocess.CompletedProcess(args,0,'')
        with self.assertRaises(subprocess.CalledProcessError):SystemdServices(run,referencer=reference).start((APPS[0],))
        self.assertEqual([c[1] for c in calls],['reset-failed','start']);self.assertEqual(released,[(APPS[0],)])

    def test_fixed_units_and_cgroup_quiescence_are_required(self):
        calls=[]
        def run(args,**kwargs):
            calls.append(args);return subprocess.CompletedProcess(args,0,'LoadState=loaded\nActiveState=inactive\nSubState=dead\nMainPID=0\nControlPID=0\nKillMode=control-group\n')
        services=SystemdServices(run);self.assertTrue(services.quiescent())
        self.assertTrue(all(c[0]=='/usr/bin/systemctl' for c in calls))
        with self.assertRaises(WorkerError):services.start(('arbitrary.service',))
        for changed in ('MainPID=12','ControlPID=9','KillMode=process','ActiveState=failed','LoadState=masked'):
            key=changed.split('=')[0]
            def unsafe(args,**kwargs):
                output=run(args,**kwargs).stdout
                lines=[changed if line.startswith(key+'=') else line for line in output.splitlines()]
                return subprocess.CompletedProcess(args,0,'\n'.join(lines))
            with self.subTest(changed=changed),self.assertRaises(WorkerError):SystemdServices(unsafe).state(APPS[0])


@unittest.skipUnless(os.name=='posix','Linux frozen runtime installation')
class FrozenRuntimeTests(unittest.TestCase):
    def installer(self):
        import importlib.util
        location=Path(__file__).resolve().parents[2]/'scripts/install-update-runtime.py'
        spec=importlib.util.spec_from_file_location('fixture_update_installer',location)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
    def test_frozen_runtime_imports_without_application_or_controller_modules(self):
        import tempfile
        project=Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'DMR_IMAGE_BUILD':'1'}):
            root=Path(directory);installer=self.installer()
            metadata=installer.install(root,project/'dashboard/dmr_dashboard',project/'deploy')
            self.assertFalse(metadata['application_self_update'])
            self.assertEqual((root/'var/lib/dmr-updates').stat().st_mode&0o777,0o700)
            self.assertEqual((root/'usr/local/sbin/dmr-app-update').stat().st_mode&0o777,0o755)
            (root/'etc').mkdir(exist_ok=True);(root/'etc/dmr-headless-image').touch()
            frozen=root/'usr/lib/dmr-updater'
            # Isolated Python ignores PYTHONPATH and user packages. Only the
            # frozen package is added; no replaceable control/remote modules exist.
            code="import sys;sys.path.insert(0,"+repr(str(frozen))+");from pathlib import Path;from dmr_dashboard import update_worker as w;assert Path(w.__file__).is_relative_to(Path("+repr(str(frozen))+"));assert w.UpdateWorker(Path("+repr(str(root))+"),services=type('FixtureServices',(),{'quiescent':lambda self:True})()).recover()['recovered'] is False"
            import sys
            result=subprocess.run([sys.executable,'-I','-B','-c',code],capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertFalse((frozen/'dmr_dashboard/control.py').exists())
            self.assertFalse((frozen/'dmr_dashboard/remote.py').exists())
    def test_factory_installer_refuses_live_settings_and_linked_destination(self):
        import tempfile
        project=Path(__file__).resolve().parents[2];installer=self.installer()
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'DMR_IMAGE_BUILD':'1'}):
            root=Path(directory);config=root/'etc/mmdvm-dmr';config.mkdir(parents=True)
            (config/'settings.json').write_text('SYNTHETIC-PRIVATE')
            with self.assertRaises(ValueError):installer.install(root,project/'dashboard/dmr_dashboard',project/'deploy')
            self.assertFalse((root/'usr').exists());(config/'settings.json').unlink()
            (root/'usr/lib').mkdir(parents=True);outside=root/'outside';outside.mkdir()
            (root/'usr/lib/dmr-updater').symlink_to(outside,target_is_directory=True)
            with self.assertRaises(ValueError):installer.install(root,project/'dashboard/dmr_dashboard',project/'deploy')
            self.assertFalse(list(outside.iterdir()))
        with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,{'DMR_IMAGE_BUILD':'0'}):
            with self.assertRaises(ValueError):installer.install(Path(directory),project/'dashboard/dmr_dashboard',project/'deploy')
    def test_factory_shell_scripts_parse(self):
        project=Path(__file__).resolve().parents[2]
        for name in ('prepare-image.sh','finalize-image.sh','revise-public-image.sh','install-appliance-features.sh','prepare-gui-test-image.sh'):
            result=subprocess.run(['/bin/sh','-n',str(project/'scripts'/name)],capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_boot_unit_order_graph_has_no_cycles(self):
        import shutil,tempfile
        if not shutil.which('systemd-analyze'):self.skipTest('systemd-analyze unavailable')
        project=Path(__file__).resolve().parents[2]
        names=('mmdvm-dmr-host.service','mmdvm-dmr-gateway.service','dmr-system-plan.service','dmr-system-update@.service','dmr-system-reboot.service','dmr-app-fetch.service','dmr-app-recover.service','dmr-app-update@.service','dmr-app-update-recover.service',*MANAGED,*BACKGROUND)
        with tempfile.TemporaryDirectory() as directory:
            units=[]
            for name in names:
                text=(project/'deploy/systemd'/name).read_text()
                # Verify the source ordering graph without installing the new
                # executable on the physical Pi. No unit is loaded or started.
                text='\n'.join('ExecStart=/usr/bin/true' if line.startswith(('ExecStart=/usr/local/sbin/dmr-app-update ','ExecStart=/usr/local/sbin/dmr-system-update ','ExecStart=/usr/local/bin/MMDVM-Host ','ExecStart=/usr/local/bin/DMRGateway ')) else line for line in text.splitlines())+'\n'
                path=Path(directory)/name;path.write_text(text);units.append(str(path))
            result=subprocess.run(['systemd-analyze','verify','--man=no',*units],capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
