import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from dmr_dashboard.control import Controller

VALID={"uart_port":"/dev/ttyAMA0","callsign":"TEST1","dmr_id":1000001,"rx_frequency":434755000,"tx_frequency":439755000,"color_code":12,"hotspot_password":"SYNTHETIC TEST PASSWORD"}
class InitialContactsTests(unittest.TestCase):
    def apply(self,controller,settings=VALID):
        # Exercise production commit/queue logic with all operating-system actions mocked.
        return Controller.execute.__wrapped__(controller,{"operation":"apply","settings":settings})
    def environment(self):
        from contextlib import ExitStack
        stack=ExitStack();directory=stack.enter_context(tempfile.TemporaryDirectory());controller=Controller(Path(directory)/'etc/mmdvm-dmr')
        original=Path.exists
        stack.enter_context(patch.object(Path,'exists',lambda p:True if p.as_posix()=='/dev/ttyAMA0' else original(p)))
        stack.enter_context(patch('dmr_dashboard.control.grp'))
        stack.enter_context(patch('dmr_dashboard.control.os.chown',create=True))
        commands=stack.enter_context(patch('dmr_dashboard.control.subprocess.run',return_value=subprocess.CompletedProcess([],0)))
        return stack,controller,commands
    def test_first_success_enqueues_without_waiting_and_later_saves_do_not_redownload(self):
        stack,controller,run=self.environment()
        with stack:
            value=self.apply(controller);self.assertEqual(value['contacts_update'],{'requested':True,'deferred':False})
            command=['systemctl','start','--no-block','dmr-ids-update.service']
            run.assert_any_call(command,check=True,capture_output=True,timeout=5)
            self.assertTrue((controller.root/'configured').is_file())
            run.reset_mock();value=self.apply(controller,{'ui_language':'en'})
            self.assertFalse(value['contacts_update']['requested'])
            self.assertFalse(any(call.args[0]==command for call in run.call_args_list))
    def test_queue_failure_does_not_undo_successful_radio_configuration(self):
        stack,controller,run=self.environment()
        with stack:
            def execute(args,**kwargs):
                if args==['systemctl','start','--no-block','dmr-ids-update.service']:raise subprocess.CalledProcessError(1,args)
                return subprocess.CompletedProcess(args,0)
            run.side_effect=execute;value=self.apply(controller)
            self.assertTrue(value['ok']);self.assertEqual(value['contacts_update'],{'requested':False,'deferred':True})
            self.assertTrue((controller.root/'configured').is_file());self.assertEqual(controller.load()['callsign'],'TEST1')
    def test_failed_configuration_does_not_enqueue_contacts(self):
        stack,controller,run=self.environment()
        with stack:
            def execute(args,**kwargs):
                if args[0]=='timedatectl' and kwargs.get('check'):raise subprocess.CalledProcessError(1,args)
                return subprocess.CompletedProcess(args,0)
            run.side_effect=execute
            with self.assertRaises(ValueError):self.apply(controller)
            self.assertFalse((controller.root/'configured').exists())
            self.assertFalse(any('dmr-ids-update.service' in call.args[0] for call in run.call_args_list))
    def test_preview_never_starts_a_system_service(self):
        with tempfile.TemporaryDirectory() as directory,patch('dmr_dashboard.control.subprocess.run') as run:
            controller=Controller(Path(directory),dry_run=True);value=controller.execute({'operation':'apply','settings':VALID})
            self.assertFalse(value['contacts_update']['requested']);run.assert_not_called()
if __name__=='__main__':unittest.main()
