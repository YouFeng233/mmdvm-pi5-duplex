"""Power operations use temporary roots, synthetic logs and simulated systemctl."""
import copy
try:import fcntl
except ImportError:fcntl=None
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard.power import Power,UNIT,EXPECTED_UNIT

@unittest.skipUnless(fcntl is not None,'Linux flock required')
class PowerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        for name in ('etc/systemd/system','etc/mmdvm-dmr','var/lib/dmr-updates','proc/sys/kernel/random'):(self.root/name).mkdir(parents=True)
        (self.root/'etc/dmr-headless-image').touch()
        self.boot=self.root/'proc/sys/kernel/random/boot_id';self.boot.write_text('11111111-1111-4111-8111-111111111111')
        self.host=self.root/'etc/mmdvm-dmr/Host.ini';self.host.write_text('[Log]\nDisplayLevel=1\n');self.host.chmod(0o640)
        (self.root/'etc/systemd/system'/UNIT).write_bytes(EXPECTED_UNIT)
        self.now=1800000000.;self.monotonic=1000.;self.commands=[];self.messages={};self.age=10
        self.failed_start=False;self.failed_reboot=False;self.monitor=True;self.active=True;self.invalid_journal=False
        self.snapshot={'demo':False,'broker':True,'now':self.now,'services':{'host':'active','gateway':'active'},'modem':{'open':True},'slots':{'1':None,'2':None}}
        self.info={'runtime_ready':True,'service_ready':True,'system_service_ready':True,'state':'idle','fetch_state':'idle','upload_active':False,'system_task_active':False,'system_maintenance':{'job':None}}
        self.mock=patch('dmr_dashboard.update_admin.status',side_effect=lambda *a,**k:copy.deepcopy(self.info));self.mock.start();self.addCleanup(self.mock.stop)
        self.power=Power(self.root,runner=self.run_command,probe=lambda:copy.deepcopy(self.snapshot),clock=lambda:self.now,uptime=lambda:self.monotonic,monitor_probe=lambda:self.monitor)
    def tearDown(self):self.mock.stop();self.temp.cleanup()
    def run_command(self,args,**kwargs):
        self.commands.append(tuple(args));output='';code=0
        if args[0]=='journalctl':
            import re
            pattern=args[-1];slot=re.search('DMR Slot ([12])',pattern)[1];direction='RF' if 'received RF' in pattern else 'network'
            if self.invalid_journal:return subprocess.CompletedProcess(args,1,'','')
            message=self.messages.get((slot,direction),'Starting protocol handlers')
            output=json.dumps({'MESSAGE':'I: 2026-01-01 00:00:00.000 '+message,'__MONOTONIC_TIMESTAMP':str(int((self.monotonic-self.age)*1e6))})+'\n'
        elif args[1]=='show':
            if args[-1]=='--property=Id,ActiveState':
                output='\n\n'.join('Id='+name+'\nActiveState='+('active' if self.active else 'activating') for name in args[2:-1])+'\n'
            elif args[2]==UNIT:output='LoadState=loaded\nExecStart={ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -B -m dmr_dashboard.power execute ; ignore_errors=no ; }\n'
            elif 'InvocationID' in args[-1]:output='ActiveState=active\nInvocationID='+'b'*32+'\n'
            else:output='LoadState=loaded\nActiveState=inactive\nResult=success\nJob=0\n'
        elif args[1]=='is-enabled':output='enabled\n'
        elif args[1]=='is-active':output='active\n' if self.active else 'activating\n';code=0 if self.active else 3
        elif args[1]=='start':code=int(self.failed_start)
        elif args[1]=='reboot':code=int(self.failed_reboot)
        return subprocess.CompletedProcess(args,code,output,'')
    def queued(self):
        token=self.power.prepare();self.power.queue(token['confirmation']);return token
    def reboots(self):return [x for x in self.commands if len(x)>1 and x[1]=='reboot']
    def test_ready_requires_guarded_unit_not_old_direct_reboot(self):
        self.assertTrue(self.power.ready());(self.root/'etc/systemd/system'/UNIT).write_text('ExecStart=systemctl reboot\n')
        self.assertFalse(self.power.status()['available'])
        with self.assertRaises(ValueError):self.power.prepare()
        self.assertFalse(self.reboots())
    def test_prepare_is_not_reboot_and_protected_record_contains_only_token_digests(self):
        value=self.power.prepare();self.assertEqual(len(value['confirmation']),43)
        record=self.power.record();self.assertEqual(record['phase'],'prepared');self.assertIn('netdata.service',record['expected_services'])
        raw=self.power.path.read_text();self.assertNotIn(value['confirmation'],raw);self.assertNotIn(value['receipt'],raw)
        self.assertEqual(self.power.path.stat().st_mode&0o777,0o600);self.assertFalse(self.reboots())
    def test_confirmation_queue_and_worker_are_one_use(self):
        token=self.power.prepare()
        for wrong in ('','X'*43):
            with self.assertRaises(ValueError):self.power.queue(wrong)
        self.power.queue(token['confirmation']);self.assertFalse(self.reboots())
        self.assertIn(('/usr/bin/systemctl','start','--no-block',UNIT),self.commands)
        self.power.execute();self.assertEqual(len(self.reboots()),1)
        with self.assertRaises(ValueError):self.power.execute()
        with self.assertRaises(ValueError):self.power.queue(token['confirmation'])
    def test_active_call_and_confirmation_race_never_reboot(self):
        self.snapshot['slots']['1']={'status':'active'}
        with self.assertRaises(ValueError):self.power.prepare()
        self.snapshot['slots']['1']=None;token=self.power.prepare();self.snapshot['slots']['2']={'status':'active'}
        with self.assertRaises(ValueError):self.power.queue(token['confirmation'])
        self.assertFalse(self.reboots())
    def test_worker_waits_for_real_short_archive_lock_then_submits_only_once(self):
        import threading,time
        self.queued();path=self.root/'run/lock/dmr-recording-writes.lock'
        fd=os.open(path,os.O_RDONLY);fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
        timer=threading.Timer(.35,lambda:os.close(fd));timer.start()
        try:
            before=time.monotonic();self.assertTrue(self.power.execute()['reboot_requested'])
            self.assertGreaterEqual(time.monotonic()-before,.3);self.assertEqual(len(self.reboots()),1)
        finally:timer.join()
    def test_worker_waits_for_submission_update_lock_then_submits_once(self):
        import threading
        self.queued();path=self.root/'run/lock/dmr-updates.lock'
        fd=os.open(path,os.O_RDONLY);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        timer=threading.Timer(.35,lambda:os.close(fd));timer.start()
        try:
            self.assertTrue(self.power.execute()['reboot_requested'])
            self.assertEqual(len(self.reboots()),1)
        finally:timer.join()
    def test_worker_rechecks_new_call_after_waiting_for_archive_lock(self):
        import threading
        self.queued();path=self.root/'run/lock/dmr-recording-writes.lock'
        fd=os.open(path,os.O_RDONLY);fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
        def release():
            self.snapshot['slots']['1']={'status':'active'};os.close(fd)
        timer=threading.Timer(.35,release);timer.start()
        try:
            with self.assertRaises(ValueError):self.power.execute()
            self.assertFalse(self.reboots());self.assertEqual(self.power.record()['phase'],'failed')
        finally:timer.join()
    def test_worker_lock_wait_is_bounded_without_entering_action(self):
        from dmr_dashboard.power import execution_guard
        from dmr_dashboard.maintenance import MaintenanceBusy
        self.queued();path=self.root/'run/lock/dmr-recording-writes.lock'
        fd=os.open(path,os.O_RDONLY);fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
        try:
            with self.assertRaises(MaintenanceBusy):
                with execution_guard(self.root,timeout=.15):self.fail('Busy guard must not enter action')
            self.assertFalse(self.reboots())
        finally:os.close(fd)
    def test_worker_does_not_retry_an_invalid_lock(self):
        import time
        self.queued();path=self.root/'run/lock/dmr-recording-writes.lock';path.chmod(0o622)
        before=time.monotonic()
        with self.assertRaises(OSError):self.power.execute()
        self.assertLess(time.monotonic()-before,.5);self.assertFalse(self.reboots())

    def test_new_call_after_queue_is_rechecked_in_worker(self):
        self.queued();self.snapshot['slots']['1']={'status':'active'}
        with self.assertRaises(ValueError):self.power.execute()
        self.assertEqual(self.power.record()['phase'],'failed');self.assertFalse(self.reboots())
    def test_missing_start_in_dashboard_is_caught_by_current_host_journal(self):
        for slot in ('1','2'):
            for direction in ('RF','network'):
                for kind in ('voice header','late entry','data header'):
                    self.messages={(slot,direction):f'DMR Slot {slot}, received {direction} {kind} from TEST to TG 91'}
                    with self.subTest(slot=slot,direction=direction,kind=kind),self.assertRaises(ValueError):self.power.prepare()
        self.assertFalse(self.reboots())
    def test_alias_cannot_masquerade_as_startup_marker(self):
        self.messages[('1','RF')]='DMR Slot 1, received RF voice header from Starting protocol handlers to TG 91'
        with self.assertRaises(ValueError):self.power.prepare()
    def test_finished_voice_and_data_are_idle_after_grace(self):
        for direction in ('RF','network'):
            phrases=(f'received {direction} end of voice transmission',f'ended {direction} data transmission',f'{direction} voice transmission lost',f'{direction} data transmission lost',f'{direction} user has timed out')
            for phrase in phrases:
                self.messages={('1',direction):'DMR Slot 1, '+phrase+' from TEST to TG 91'}
                with self.subTest(phrase=phrase):self.power.prepare()
        self.messages={('2','network'):'DMR Slot 2, network watchdog has expired'};self.power.prepare()
    def test_insufficient_journal_log_level_and_idle_grace_refuse(self):
        self.invalid_journal=True
        with self.assertRaises(ValueError):self.power.prepare()
        self.invalid_journal=False;self.age=1
        with self.assertRaises(ValueError):self.power.prepare()
        self.age=10;self.host.write_text('[Log]\nDisplayLevel=0\n')
        with self.assertRaises(ValueError):self.power.prepare()
    def test_unknown_stale_demo_and_nan_telemetry_refuse(self):
        baseline=copy.deepcopy(self.snapshot)
        for change in ({'broker':False},{'demo':True},{'now':self.now-20},{'now':float('nan')},{'modem':{'open':False}},{'services':{'host':'failed','gateway':'active'}},{'slots':{'1':{'status':'stale'},'2':None}}):
            self.snapshot={**copy.deepcopy(baseline),**change}
            with self.subTest(change=change),self.assertRaises(ValueError):self.power.prepare()
        self.assertFalse(self.reboots())

    def test_confirmation_expires_and_cannot_cross_boot(self):
        value=self.power.prepare();self.monotonic+=61
        with self.assertRaises(ValueError):self.power.queue(value['confirmation'])
        self.monotonic=1000;value=self.power.prepare();self.boot.write_text('22222222-2222-4222-8222-222222222222')
        with self.assertRaises(ValueError):self.power.queue(value['confirmation'])
        self.assertFalse(self.reboots())
    def test_queued_job_expiry_refuses_reboot(self):
        self.queued();self.monotonic+=61
        with self.assertRaises(ValueError):self.power.execute()
        self.assertFalse(self.reboots())
    def test_recording_shared_write_lock_prevents_prepare(self):
        lock=self.root/'run/lock/dmr-recording-writes.lock';lock.parent.mkdir(parents=True,exist_ok=True)
        with lock.open('wb') as f:
            lock.chmod(0o600);fcntl.flock(f,fcntl.LOCK_SH|fcntl.LOCK_NB)
            with self.assertRaises(OSError):self.power.prepare()
        self.assertFalse(self.reboots())
    def test_update_or_upload_activity_prevents_prepare(self):
        baseline=copy.deepcopy(self.info)
        for change in ({'state':'maintaining'},{'state':'recovery_required'},{'fetch_state':'downloading'},
                       {'upload_active':True},{'system_task_active':True},{'system_maintenance':{'job':{'phase':'installing'}}}):
            self.info={**copy.deepcopy(baseline),**change}
            with self.subTest(change=change),self.assertRaises(ValueError):self.power.prepare()
        self.assertFalse(self.reboots())
    def test_failures_do_not_report_success(self):
        token=self.power.prepare();self.failed_start=True
        with self.assertRaises(ValueError):self.power.queue(token['confirmation'])
        self.assertEqual(self.power.record()['phase'],'failed');self.assertFalse(self.reboots())
        self.failed_start=False;token=self.queued();self.failed_reboot=True
        with self.assertRaises(ValueError):self.power.execute()
        self.assertEqual(self.power.recovery(token['receipt'])['phase'],'failed')
    def test_recovery_requires_boot_change_and_actual_service_readiness(self):
        token=self.queued();self.power.execute()
        self.assertEqual(self.power.recovery(token['receipt'])['phase'],'rebooting')
        self.boot.write_text('22222222-2222-4222-8222-222222222222')
        self.active=False;self.assertEqual(self.power.recovery(token['receipt'])['phase'],'starting')
        self.active=True;self.monitor=False;self.assertEqual(self.power.recovery(token['receipt'])['phase'],'starting')
        self.monitor=True;self.snapshot['modem']['open']=False;self.assertEqual(self.power.recovery(token['receipt'])['phase'],'starting')
        self.snapshot['modem']['open']=True;self.assertEqual(self.power.recovery(token['receipt'])['phase'],'recovered')
        with self.assertRaises(ValueError):self.power.recovery('A'*43)
        self.now+=3601
        with self.assertRaises(ValueError):self.power.recovery(token['receipt'])
    def test_controller_flags_only_proved_invalid_recovery_receipts(self):
        from dmr_dashboard.control import Controller
        token=self.queued();self.power.execute()
        controller=Controller(self.root/'etc/mmdvm-dmr')
        with patch('dmr_dashboard.power.Power',return_value=self.power):
            rejected=controller.execute({'operation':'power_recovery','settings':{'receipt':'A'*43}})
            self.assertEqual((rejected['ok'],rejected['invalid_receipt']),(False,True))
            self.now-=60
            waiting=controller.execute({'operation':'power_recovery','settings':{'receipt':token['receipt']}})
            self.assertTrue(waiting['ok']);self.assertEqual(waiting['phase'],'starting')
            self.assertNotIn('invalid_receipt',waiting)
    def test_recovery_clock_step_does_not_revoke_valid_receipt(self):
        token=self.queued();self.power.execute()
        self.boot.write_text('22222222-2222-4222-8222-222222222222')
        self.now-=120
        value=self.power.recovery(token['receipt'])
        self.assertEqual((value['phase'],value['checks']['clock_ready']),('starting',False))
        self.now+=120
        self.assertEqual(self.power.recovery(token['receipt'])['phase'],'recovered')
    def test_recovery_probe_timeouts_keep_waiting_without_rebooting(self):
        token=self.queued();self.power.execute()
        self.boot.write_text('22222222-2222-4222-8222-222222222222')
        runner=self.power.runner
        def timeout(args,**kwargs):
            if args[-1]=='--property=Id,ActiveState':raise subprocess.TimeoutExpired(args,kwargs['timeout'])
            return runner(args,**kwargs)
        self.power.runner=timeout;before=len(self.reboots())
        value=self.power.recovery(token['receipt'])
        self.assertEqual(value['phase'],'starting')
        self.assertTrue(all(value['checks'][name] is False for name in self.power.record()['expected_services']))
        self.assertEqual(len(self.reboots()),before)
        self.power.runner=runner
        self.power.monitor_probe=lambda:(_ for _ in ()).throw(OSError('synthetic offline monitor'))
        self.assertEqual(self.power.recovery(token['receipt'])['phase'],'starting')
    def test_recovery_rejects_incomplete_or_duplicate_service_observation(self):
        token=self.queued();self.power.execute()
        self.boot.write_text('22222222-2222-4222-8222-222222222222')
        runner=self.power.runner
        for output in ('Id=netdata.service\nActiveState=active\n','Id=netdata.service\nActiveState=active\n\nId=netdata.service\nActiveState=active\n'):
            def partial(args,**kwargs):
                if args[-1]=='--property=Id,ActiveState':return subprocess.CompletedProcess(args,0,output,'')
                return runner(args,**kwargs)
            self.power.runner=partial
            self.assertEqual(self.power.recovery(token['receipt'])['phase'],'starting')
        self.power.runner=runner
    def test_protected_record_tampering_refuses(self):
        token=self.power.prepare();self.power.path.chmod(0o644)
        with self.assertRaises(ValueError):self.power.queue(token['confirmation'])
    def test_unknown_slot_status_refuses(self):
        self.snapshot['slots']['1']={'status':'UNRECOGNIZED'}
        with self.assertRaises(ValueError):self.power.prepare()

    def test_submission_timeout_revokes_request_before_worker_can_execute(self):
        token=self.power.prepare();runner=self.power.runner
        def timeout(args,**kwargs):
            if args[1]=='start':raise subprocess.TimeoutExpired(args,5)
            return runner(args,**kwargs)
        self.power.runner=timeout
        with self.assertRaises(ValueError):self.power.queue(token['confirmation'])
        self.assertEqual(self.power.record()['phase'],'failed')
        with self.assertRaises(ValueError):self.power.execute()
        self.assertFalse(self.reboots())
    def test_reboot_command_timeout_waits_for_boot_proof(self):
        token=self.queued();runner=self.power.runner
        def timeout(args,**kwargs):
            if args[1]=='reboot':raise subprocess.TimeoutExpired(args,5)
            return runner(args,**kwargs)
        self.power.runner=timeout;self.assertTrue(self.power.execute()['confirmation_pending'])
        self.monotonic+=90;self.assertEqual(self.power.recovery(token['receipt'])['phase'],'rebooting')
        self.boot.write_text('22222222-2222-4222-8222-222222222222')
        self.assertEqual(self.power.recovery(token['receipt'])['phase'],'recovered')
    def test_unexecuted_confirmation_does_not_claim_success_after_external_boot(self):
        token=self.queued();self.boot.write_text('22222222-2222-4222-8222-222222222222')
        value=self.power.recovery(token['receipt'])
        self.assertEqual(value['phase'],'failed');self.assertFalse(value['services_restored'])
    def test_world_readable_host_configuration_refuses(self):
        self.host.chmod(0o644)
        with self.assertRaises(ValueError):self.power.prepare()

    def installer(self):
        import importlib.util
        path=Path(__file__).resolve().parents[2]/'scripts/install-power-component.py'
        spec=importlib.util.spec_from_file_location('power_component_test',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module
    def test_component_install_only_reloads_units_and_keeps_backup(self):
        module=self.installer();target=self.root/'etc/systemd/system'/UNIT;target.write_bytes(module.OLD_UNIT)
        source=self.root/'new.service';source.write_bytes(EXPECTED_UNIT);calls=[]
        def runner(args,**kwargs):calls.append(args);return subprocess.CompletedProcess(args,0,'','')
        result=module.install(self.root,source,runner=runner)
        self.assertTrue(result['changed']);self.assertFalse(result['reboot_executed'])
        self.assertEqual(calls,[['/usr/bin/systemctl','daemon-reload']]);self.assertEqual(target.read_bytes(),EXPECTED_UNIT)
        self.assertEqual(next((self.root/'var/backups/dmr-power').glob('*.service')).read_bytes(),module.OLD_UNIT)
        self.assertFalse(module.install(self.root,source,runner=runner)['changed'])
    def test_component_install_refuses_unknown_unit_and_restores_on_reload_failure(self):
        module=self.installer();target=self.root/'etc/systemd/system'/UNIT;source=self.root/'new.service';source.write_bytes(EXPECTED_UNIT)
        target.write_text('UNKNOWN UNIT')
        with self.assertRaises(ValueError):module.install(self.root,source,runner=lambda *a,**k:None)
        self.assertEqual(target.read_text(),'UNKNOWN UNIT')
        target.write_bytes(module.OLD_UNIT);calls=[]
        def runner(args,**kwargs):
            calls.append(args)
            if len(calls)==1:raise subprocess.CalledProcessError(1,args)
            return subprocess.CompletedProcess(args,0,'','')
        with self.assertRaises(subprocess.CalledProcessError):module.install(self.root,source,runner=runner)
        self.assertEqual(target.read_bytes(),module.OLD_UNIT);self.assertEqual(len(calls),2)

    def test_legacy_update_reboot_cannot_bypass_confirmation(self):
        from dmr_dashboard.update_admin import queue_system
        info={'maintenance_ready':True,'system_service_ready':True,'system_maintenance':{'supported':True,'job':{'phase':'succeeded','reboot_required':True}},'system_task_active':False,'upload_active':False}
        with patch('dmr_dashboard.update_admin.status',return_value=info),self.assertRaises(ValueError):
            queue_system(self.root,'reboot',{},runner=self.run_command)
        self.assertFalse(any(x[1]=='start' for x in self.commands if x[0]=='/usr/bin/systemctl'));self.assertFalse(self.reboots())
    def test_host_invocation_change_during_idle_check_refuses(self):
        runner=self.power.runner;calls=0
        def changed(args,**kwargs):
            nonlocal calls
            result=runner(args,**kwargs)
            if args[0]=='/usr/bin/systemctl' and args[1]=='show' and args[2]=='mmdvm-dmr-host.service':
                calls+=1
                if calls==2:result.stdout=result.stdout.replace('b'*32,'c'*32)
            return result
        self.power.runner=changed
        with self.assertRaises(ValueError):self.power.prepare()
        self.assertFalse(self.reboots())
