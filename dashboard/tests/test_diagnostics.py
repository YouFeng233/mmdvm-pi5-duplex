import subprocess
import unittest
from unittest.mock import patch
from dmr_dashboard.diagnostics import modem_status

class DiagnosticsTests(unittest.TestCase):
    def test_only_current_invocation_proves_board_ready(self):
        invocation='a'*32
        def command(args,**kwargs):
            if args[0]=='systemctl':return subprocess.CompletedProcess(args,0,'InvocationID='+invocation+'\nActiveState=active\n','')
            self.assertIn('_SYSTEMD_INVOCATION_ID='+invocation,args)
            return subprocess.CompletedProcess(args,0,'Starting protocol handlers\nMMDVM protocol version: 1, description: TEST legacy dual\n','')
        with patch('dmr_dashboard.diagnostics.subprocess.run',side_effect=command):
            result=modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})
        self.assertTrue(result['open']);self.assertEqual(result['protocol'],1)
        with patch('dmr_dashboard.diagnostics.subprocess.run',return_value=subprocess.CompletedProcess([],0,'InvocationID='+invocation+'\nActiveState=activating\n','')):
            result=modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})
        self.assertFalse(result['open'])

    def status_for(self, journal):
        def command(args, **kwargs):
            if args[0] == 'systemctl':
                return subprocess.CompletedProcess(args, 0, 'InvocationID='+'a'*32+'\nActiveState=active\n', '')
            self.assertIn('_SYSTEMD_INVOCATION_ID='+'a'*32, args)
            self.assertIn('--reverse', args)
            pattern = next(arg for arg in args if arg.startswith('--grep='))
            for line in journal.splitlines():
                self.assertTrue(any(marker in line for marker in pattern[7:].split('|')), line)
            return subprocess.CompletedProcess(args, 0, '\n'.join(reversed(journal.splitlines())), '')
        with patch('dmr_dashboard.diagnostics.subprocess.run', side_effect=command):
            return modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})

    def test_later_link_failures_override_success_in_same_invocation(self):
        failures = {
            'Opening the MMDVM':'initializing',
            'Closing the MMDVM':'closed',
            'No reply from the modem for some time, resetting it':'no_reply',
            'Error when reading from the modem':'read',
            'Unable to read the firmware version after six attempts':'firmware',
            'Received a NAK to the SET_FREQ command from the modem':'freq',
            'Received a NAK to the SET_CONFIG command from the modem':'config',
        }
        for message, problem in failures.items():
            with self.subTest(message=message):
                result = self.status_for('Starting protocol handlers\n'+message)
                self.assertFalse(result['open'])
                self.assertEqual(result['problem'], problem)

    def test_only_completed_recovery_restores_readiness(self):
        reset = 'Starting protocol handlers\nNo reply from the modem for some time, resetting it\nClosing the MMDVM\nOpening the MMDVM\nMMDVM protocol version: 1, description: TEST legacy dual\n'
        self.assertFalse(self.status_for(reset)['open'])
        recovered = reset+'The modem is answering again\n'
        result = self.status_for(recovered)
        self.assertTrue(result['open'])
        self.assertNotIn('problem', result)
        self.assertFalse(self.status_for(recovered+'Error when reading from the modem')['open'])

    def test_missing_evidence_and_command_failure_do_not_prove_readiness(self):
        self.assertFalse(self.status_for('')['open'])
        self.assertFalse(self.status_for('MMDVM protocol version: 1, description: TEST')['open'])
        with patch('dmr_dashboard.diagnostics.subprocess.run', side_effect=subprocess.TimeoutExpired('journalctl',2)):
            result=modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})
        self.assertFalse(result['open'])
        self.assertEqual(result['problem'],'diagnostics_unavailable')

    def test_no_retained_journal_matches_is_unknown_not_a_failed_connection(self):
        def command(args, **kwargs):
            if args[0]=='systemctl':return subprocess.CompletedProcess(args,0,'InvocationID='+'a'*32+'\nActiveState=active\n','')
            self.assertFalse(kwargs['check'])
            return subprocess.CompletedProcess(args,1,'','')
        with patch('dmr_dashboard.diagnostics.subprocess.run',side_effect=command):
            result=modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})
        self.assertIsNone(result['open']);self.assertEqual(result['problem'],'connection_evidence_unavailable')
        self.assertEqual(result['port'],'/dev/ttyAMA0')
        self.assertIsNone(self.status_for('')['open'])

    def test_journal_error_and_timeout_are_unknown_not_connection_failures(self):
        def command(args, **kwargs):
            if args[0]=='systemctl':return subprocess.CompletedProcess(args,0,'InvocationID='+'a'*32+'\nActiveState=active\n','')
            return subprocess.CompletedProcess(args,1,'','Synthetic journal read error')
        with patch('dmr_dashboard.diagnostics.subprocess.run',side_effect=command):
            result=modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})
        self.assertIsNone(result['open']);self.assertEqual(result['problem'],'diagnostics_unavailable')
        with patch('dmr_dashboard.diagnostics.subprocess.run',side_effect=subprocess.TimeoutExpired('journalctl',2)):
            self.assertIsNone(modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})['open'])
