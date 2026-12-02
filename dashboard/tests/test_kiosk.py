import http.server
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from dmr_dashboard import kiosk

@unittest.skipUnless(os.name == 'posix', 'Linux kiosk lifecycle')
class KioskLifecycleTests(unittest.TestCase):
    def exercise_recovery(self, failure):
        class Health(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{}')
            def log_message(self, *args): pass
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Health)
        serving=threading.Thread(target=server.serve_forever,daemon=True)
        serving.start()
        stop=threading.Event()
        errors=[]
        with tempfile.TemporaryDirectory() as directory:
            runtime=Path(directory)
            counter=runtime/'launch-count'
            browser=runtime/'browser'
            browser.write_text('''#!/usr/bin/env python3
from pathlib import Path
import json,os,time
counter=Path(COUNTER)
number=int(counter.read_text())+1 if counter.exists() else 1
counter.write_text(str(number))
pending=b'';navigations=0;ready=False;crashed=False
while True:
    data=os.read(3,65536)
    if not data:break
    pending+=data
    while b'\\0' in pending:
        raw,pending=pending.split(b'\\0',1)
        message=json.loads(raw);method=message['method'];result={}
        if method=='Target.getTargets':result={'targetInfos':[{'targetId':'page','type':'page'}]}
        if method=='Target.attachToTarget':result={'sessionId':'session'}
        if method=='Page.navigate':navigations+=1
        if method=='Runtime.evaluate':
            ready=navigations>=2 and not(number==1 and FAILURE=='blank')
            result={'result':{'value':ready}}
        encoded=json.dumps({'id':message['id'],'result':result}).encode()+b'\\0'
        # Exercise real fd mapping and messages fragmented across socket reads.
        os.write(4,encoded[:5]);time.sleep(.002);os.write(4,encoded[5:])
        if method=='Target.detachFromTarget' and number==1 and FAILURE=='crash':
            os.write(4,json.dumps({'method':'Target.targetCrashed','params':{'targetId':'page'}}).encode()+b'\\0')
'''.replace('COUNTER',repr(str(counter))).replace('FAILURE',repr(failure)),encoding='utf-8')
            browser.chmod(0o755)
            url='http://127.0.0.1:'+str(server.server_port)+'/'
            def start():
                try:
                    kiosk.run(runtime_dir=runtime,browser=str(browser),url=url,
                              startup_timeout=1.5,retry_delay=.05,navigate_interval=.15,stop=stop)
                except BaseException as error: errors.append(error)
            worker=threading.Thread(target=start)
            worker.start()
            try:
                deadline=time.monotonic()+12
                while time.monotonic()<deadline:
                    if counter.exists() and counter.read_text().strip()=='2':break
                    if errors:raise errors[0]
                    time.sleep(.05)
                self.assertTrue(counter.exists(),'browser was never started')
                self.assertEqual(counter.read_text().strip(),'2','startup did not recover')
                time.sleep(2)
                self.assertEqual(counter.read_text().strip(),'2','healthy page restarted')
                self.assertEqual(kiosk.run(runtime_dir=runtime,browser=str(browser),url=url,stop=stop),0)
                self.assertEqual(counter.read_text().strip(),'2','a duplicate kiosk started')
                self.assertEqual((runtime/'dmr-kiosk-profile').stat().st_mode & 0o777,0o700)
            finally:
                stop.set();worker.join(timeout=8)
                server.shutdown();server.server_close();serving.join(timeout=2)
            self.assertFalse(worker.is_alive(),'kiosk did not stop its child')
            self.assertFalse(errors,repr(errors))

    def test_recovers_blank_startup_and_keeps_ready_page(self):
        self.exercise_recovery('blank')

    def test_recovers_renderer_crash_and_keeps_ready_page(self):
        self.exercise_recovery('crash')