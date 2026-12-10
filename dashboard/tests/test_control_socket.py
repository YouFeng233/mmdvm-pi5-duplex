"""Real disposable controller process: disconnected clients never restart writes."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from dmr_dashboard.control import request

class ControlSocketTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.path=self.root/'control.sock';self.gate=self.root/'release'
        script=self.root/'controller.py'
        script.write_text("""import sys,time
from pathlib import Path
from dmr_dashboard.control import Controller,main
root=Path(sys.argv[1]);sys.argv=sys.argv[1:]
original=Controller.execute
def execute(self,message):
 if message.get('operation')=='synthetic_unexpected_error':raise RuntimeError('synthetic-controller-failure')
 if message.get('operation')=='synthetic_slow_write':
  (root/'started').write_text('started')
  while not (root/'release').exists():time.sleep(.01)
  with (root/'applied').open('a') as f:f.write('1')
  return {'ok':True}
 return original(self,message)
Controller.execute=execute
sys.argv=['controller','--dry-run','--root',str(root/'config'),'--socket',str(root/'control.sock')]
main()
""")
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}
        self.process=subprocess.Popen([sys.executable,'-B',str(script),str(self.root)],env=env,
                                      stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        self.wait(lambda:self.path.exists())
        self.check_live()
    def tearDown(self):
        if self.process.poll() is None:self.process.terminate()
        try:self.process.communicate(timeout=5)
        except subprocess.TimeoutExpired:self.process.kill();self.process.communicate()
        self.temp.cleanup()
    def wait(self,predicate):
        end=time.monotonic()+8
        while time.monotonic()<end:
            if self.process.poll() is not None:raise AssertionError(self.process.communicate()[1].decode())
            if predicate():return
            time.sleep(.01)
        raise AssertionError('Disposable fixture condition timed out')
    def check_live(self):
        self.assertTrue(request('maintenance_capabilities',socket_path=self.path)['ok'])
        self.assertIsNone(self.process.poll())
    def test_partial_request_disconnect_does_not_kill_controller(self):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.connect(str(self.path));client.sendall(b'{')
        self.check_live()
    def test_lost_response_does_not_repeat_or_cancel_accepted_write(self):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.connect(str(self.path))
            client.sendall(json.dumps({'operation':'synthetic_slow_write'}).encode()+b'\n')
            self.wait(lambda:(self.root/'started').exists())
        self.gate.write_text('continue')
        self.wait(lambda:(self.root/'applied').exists())
        self.check_live();self.check_live()
        self.assertEqual((self.root/'applied').read_text(),'1')
    def test_unexpected_operation_error_is_sanitized_and_controller_survives(self):
        result=request('synthetic_unexpected_error',socket_path=self.path)
        self.assertEqual(result,{'ok':False,'error':'控制服务发生错误'})
        self.check_live()
    def test_duplicate_daemon_probe_preserves_existing_controller(self):
        duplicate=subprocess.run([sys.executable,'-B','-m','dmr_dashboard.control','--dry-run',
                                  '--root',str(self.root/'other-config'),'--socket',str(self.path)],
                                 capture_output=True,timeout=8)
        self.assertEqual(duplicate.returncode,2)
        self.assertIn(b'already in use',duplicate.stderr)
        self.check_live()
