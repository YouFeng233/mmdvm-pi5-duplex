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
            return subprocess.CompletedProcess(args,0,'MMDVM protocol version: 1, description: TEST legacy dual\nStarting protocol handlers\n','')
        with patch('dmr_dashboard.diagnostics.subprocess.run',side_effect=command):
            result=modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})
        self.assertTrue(result['open']);self.assertEqual(result['protocol'],1)
        with patch('dmr_dashboard.diagnostics.subprocess.run',return_value=subprocess.CompletedProcess([],0,'InvocationID='+invocation+'\nActiveState=activating\n','')):
            result=modem_status({'uart_port':'/dev/ttyAMA0','uart_speed':115200})
        self.assertFalse(result['open'])
