"""Throwaway local-only UI fixture: no modem, BM, MQTT or system service access."""
import os,sys,tempfile,threading,http.client,json,hashlib
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
assert os.environ.get('DMR_PRIVACY_UI_FIXTURE')=='1'
P=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(P/'dashboard'),str(P/'dashboard/tests')]
from dmr_dashboard.control import Controller
from dmr_dashboard.privacy import PrivacyManager
from dmr_dashboard.auth import Auth
from dmr_dashboard.state import State
from dmr_dashboard.server import handler
from test_privacy import Service
backend_sources={path.relative_to(P).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in [P/'dashboard/dmr_dashboard/privacy.py',P/'dashboard/dmr_dashboard/control.py',P/'dashboard/dmr_dashboard/server.py',P/'dashboard/tests/test_privacy.py']}
with tempfile.TemporaryDirectory() as directory:
 root=Path(directory);controller=Controller(root/'config',dry_run=True)
 controller.execute({'operation':'apply','settings':{'callsign':'TEST1','dmr_id':1000001}})
 controller._privacy_manager=PrivacyManager(controller.root,dry_run=True,runner=Service())
 auth=Auth(root/'auth.sqlite');auth.bootstrap('admin','Local-test-password-only')
 state=State(root/'calls.sqlite')
 def control(operation,data=None):return controller.execute({'operation':operation,**({'settings':data} if data is not None else {})})
 server=ThreadingHTTPServer(('127.0.0.1',8081),handler(state,auth,controller=control))
 threading.Thread(target=server.serve_forever,daemon=True).start()
 class Relay(BaseHTTPRequestHandler):
  def relay(self):
   if self.command=='GET' and self.path=='/__fixture/provenance':
    data=json.dumps(backend_sources).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data);return
   connection=http.client.HTTPConnection('127.0.0.1',8081,timeout=45)
   body=self.rfile.read(int(self.headers.get('Content-Length','0')))
   headers={k:v for k,v in self.headers.items() if k.lower() not in ('connection','accept-encoding')}
   connection.request(self.command,self.path,body,headers);response=connection.getresponse();data=response.read()
   self.send_response(response.status)
   for name,value in response.getheaders():
    if name.lower() not in ('connection','server','date','content-length'):self.send_header(name,value)
   self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data);connection.close()
  do_GET=relay
  do_POST=relay
 proxy=ThreadingHTTPServer(('0.0.0.0',8080),Relay)
 print('LOCAL_PRIVACY_UI_FIXTURE_READY',flush=True);proxy.serve_forever()
