"""Synthetic local-only browser fixture. Never installed in production."""
import argparse,sys,json,tempfile,threading,http.client,os,wave,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
assert os.environ.get('DMR_RECORDING_UI_FIXTURE')=='1'
parser=argparse.ArgumentParser()
parser.add_argument('--wav',type=Path,required=True)
parser.add_argument('--bind',default='127.0.0.1')
parser.add_argument('--port',type=int,default=8080)
args=parser.parse_args()
project=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(project/'dashboard'),str(project/'tests')]
from dmr_dashboard.recording_store import RecordingStore
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.recording_rpc import Server,request
from dmr_dashboard.server import handler
from dmr_dashboard.state import State
from dmr_dashboard.auth import Auth
from dmr_dashboard.recording_config import DEFAULTS,validate
import copy
from test_recording_dmr import packet
root=Path(tempfile.mkdtemp(prefix='recording-ui-fixture-'))
clock=[1700000000.]
store=RecordingStore(root/'recordings',root/'writes.lock',wall=lambda:clock[0])
with wave.open(str(args.wav),'rb') as audio:
 assert (audio.getnchannels(),audio.getsampwidth(),audio.getframerate(),audio.getnframes())==(1,2,8000,19200),'Use the generated 120-frame synthetic WAV'
 pcm=audio.readframes(audio.getnframes())
for n in range(52):
 slot=n%2+1
 h=store.start(parse(packet(slot=slot,target=9+slot)),'RF' if slot==1 else 'NET',0)
 store.write(h,pcm);store.finish(h,dict(ended_reason='ptt_release',packets=40,missing_packets=0,corrected_bits=0,erased_frames=0))
 clock[0]+=60
class Backend:
 def listing(self,**options):return store.listing(**options)
 def open_audio(self,identifier):return store.open_audio(identifier)
 def status(self):return dict(store.status(),enabled=False,nfs_enabled=fixture_configuration['nfs_enabled'],archive_worker={'busy':False,'foreign_worker':False,'warning':''},free_bytes=12*1024**3,total_bytes=int(29.7*1024**3))
rpc=Server(root/'service.sock',Backend(),{os.geteuid()})
threading.Thread(target=rpc.serve_forever,daemon=True).start()
read=lambda operation,filters=None:request(operation,filters,socket_path=root/'service.sock',expected_uid=os.geteuid())
state=State(root/'calls.sqlite',demo=True)
auth=Auth(root/'auth.sqlite');auth.bootstrap('synthetic-admin','SyntheticTestOnly-829')
fixture_configuration=copy.deepcopy(DEFAULTS)
def controller(operation,data=None):
 global fixture_configuration
 if operation=='public_preferences':return {'ui_language':'zh-CN'}
 if operation=='recording_status':return {'ok':True,'installed':True,'ready':True,'can_apply':True,
     'starting':False,'active_writers':0,'queued_frames':0,'busy_io':False,'pending_archive':0,'archive_worker':{'busy':False,'foreign_worker':False,'warning':''},'configuration':fixture_configuration,'previous_directories':[],'warning':''}
 if operation=='recording_apply':
  changes=validate(data,partial=True);fixture_configuration=validate({**fixture_configuration,**changes})
  return {'ok':True,'ready':True,'starting':False,'radio_restarted':False}
 if operation=='power_status':return {'ok':False,'error':'配置服务未启动'}
 raise ValueError('unsupported synthetic operation')
backend_http=ThreadingHTTPServer(('127.0.0.1',0),handler(state,auth,allow_lan_admin=True,recordings=read,controller=controller))
threading.Thread(target=backend_http.serve_forever,daemon=True).start()
class Proxy(BaseHTTPRequestHandler):
 def forward(self):
  connection=http.client.HTTPConnection('127.0.0.1',backend_http.server_port,timeout=10)
  headers=dict(self.headers);headers['X-DMR-LAN-Client']='127.0.0.1';headers['X-Forwarded-Proto']='http'
  size=int(self.headers.get('Content-Length','0'))
  if size>8192:self.send_error(413);return
  body=self.rfile.read(size) if size else None
  connection.request(self.command,self.path,body=body,headers=headers)
  response=connection.getresponse();data=response.read()
  changed=False
  if self.command=='GET' and response.status==200 and self.path.split('?')[0] in ('/recordings','/settings/recording'):
   data=data.replace(b'<div class="settings-page recordings-page">',b'<div class="settings-page recordings-page"><p>SYNTHETIC UI TEST - no radio connected</p><p class="synthetic-fixture-tag">SYNTHETIC UI TEST</p>' ,1);changed=True
  if self.command=='GET' and response.status==200 and self.path.split('?')[0]=='/recordings.css':
   data+=b'.synthetic-fixture-tag{position:fixed;bottom:8px;right:8px;z-index:10;padding:3px 7px!important;margin:0!important;font:12px sans-serif!important;background:#2e363f;color:#ffd59a!important;border:1px solid #59616a;pointer-events:none}';changed=True
  self.send_response(response.status)
  for name,value in response.getheaders():
   if name.lower() not in ('server','date','connection','transfer-encoding') and not (changed and name.lower()=='content-length'):self.send_header(name,value)
  if changed:self.send_header('Content-Length',str(len(data)))
  self.end_headers()
  if self.command!='HEAD':self.wfile.write(data)
  connection.close()
 do_GET=forward;do_POST=forward;do_HEAD=forward
 def log_message(self,*_):pass
print('READY synthetic recording fixture; no capture or external radio connection',flush=True)
ThreadingHTTPServer((args.bind,args.port),Proxy).serve_forever()
