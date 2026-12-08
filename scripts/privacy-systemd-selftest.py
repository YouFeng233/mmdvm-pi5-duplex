#!/usr/bin/python3
"""Real systemd integration inside a disposable ARM64 QEMU image, no real RF."""
import base64,hashlib,http.client,importlib.util,json,os,platform,pty,pwd,grp,signal,socket,struct,subprocess,sys,threading,time,traceback
from pathlib import Path
sys.path.insert(0,'/opt/dmr-dashboard')
T=Path('/opt/dmr-test');ROOT=Path('/etc/mmdvm-dmr')
A=bytes(range(32));B=b'\xff'*32
checks={};details={};radio=None;failure=None

def stage(value):print('DMR_PRIVACY_SYSTEMD_STAGE='+value,flush=True)
def command(args,check=True,timeout=60):return subprocess.run(args,capture_output=True,text=True,check=check,timeout=timeout)
def unit(name,prop='MainPID'):return command(['systemctl','show',name+'.service','--property='+prop,'--value']).stdout.strip()
def active(name):return command(['systemctl','is-active','--quiet',name+'.service'],False).returncode==0
def wait(fn,timeout=90):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  if radio and radio.error:raise RuntimeError('Virtual board: '+radio.error)
  try:
   result=fn()
   if result:return result
  except (OSError,ValueError,http.client.HTTPException):pass
  time.sleep(.15)
 raise RuntimeError('Condition timed out')
credentials={}
def http_request(path,data=None,auth=True):
 c=http.client.HTTPConnection('127.0.0.1',8080,timeout=170)
 headers={'Origin':'http://127.0.0.1:8080','Content-Type':'application/json',**(credentials if auth else {})}
 c.request('POST' if data is not None else 'GET',path,json.dumps(data) if data is not None else None,headers)
 r=c.getresponse();raw=r.read();status=r.status;headers=dict(r.getheaders());c.close()
 assert A.hex().encode() not in raw and B.hex().encode() not in raw,'Key returned by HTTP'
 return status,headers,json.loads(raw)
def post(path,data):
 status,_,result=http_request(path,data);assert status==200,(path,status,result);return result
def privacy(enabled,key=b'',key_id=1,delete=False):
 return post('/api/privacy',{'enabled':enabled,'key_id':key_id,'key_hex':key.hex(),'delete_key':delete})
def inspect(lines,alternate=False):
 if not lines:return []
 result=subprocess.run([str(T/'inspector'),*(['--alternate-test-key'] if alternate else [])],input='\n'.join(lines)+'\n',capture_output=True,text=True,check=True,timeout=30)
 return [json.loads(row) for row in result.stdout.splitlines()]
def frames_for(board,slot):return [f[4:37] for f in board if f[2]==(0x18 if slot==1 else 0x1a)]
def cipher(board,voice,slot,key_id,alternate=False):
 frames=frames_for(board,slot);rows=inspect(['I '+f.hex() for f in frames]);mi=None;count=0;lines=[];embedded=0
 for frame,row in zip(frames,rows):
  if row['kind']=='lc':
   lc=bytes.fromhex(row['lc']);assert lc[1]==0x10 and lc[2]&0x40
  elif row['kind']=='pi':assert mi is None and count==0 and row['key_id']==key_id and row['algorithm']==0x25;mi=row['mi'];assert mi
  elif row['kind']=='voice':
   assert mi is not None and row['a']==(count%6==0)
   if not row['a']:assert row['cc']==1 and not row['pi_bit']
   if 'embedded_lc' in row:
    lc=bytes.fromhex(row['embedded_lc']);assert lc[1]==0x10 and lc[2]&0x40;embedded+=1
   lines.append(f'D {mi} {count//6} {count%6} '+frame.hex());count+=1
  else:assert row['type']==9
 assert count>=12 and embedded>=2
 expected=inspect(['P '+voice.hex()])[0]['parameters']
 assert all(row['parameters']==expected for row in inspect(lines,alternate))
 if alternate:assert any(row['parameters']!=expected for row in inspect(lines,False)),'Old key still decrypts rotated audio'
 return {'slot':slot,'key_id':key_id,'mi':mi,'voice_bursts':count,'embedded_lcs':embedded}
def plaintext(board,voice,slot):
 frames=frames_for(board,slot);rows=inspect(['I '+f.hex() for f in frames]);voices=[]
 for frame,row in zip(frames,rows):
  if row['kind']=='lc':assert not(bytes.fromhex(row['lc'])[2]&0x40)
  elif row['kind']=='voice':voices.append(frame)
  else:assert row['kind']=='data' and row['type']==9
 assert len(voices)>=12
 expected=inspect(['P '+voice.hex()])[0]['parameters']
 assert all(row['parameters']==expected for row in inspect(['P '+f.hex() for f in voices]))
 return {'slot':slot,'voice_bursts':len(voices),'pi_absent':True}
def snapshots():return {n:(ROOT/n).read_bytes() if (ROOT/n).exists() else None for n in ('RFPrivacy.key','Privacy.json','Host.ini')}
def ledger():
 p=Path('/var/lib/mmdvm-dmr/privacy')/(hashlib.sha256(A).hexdigest()+'.state')
 data=p.read_bytes();assert len(data)==52 and data[:8]==b'DMRMI01\n';return int.from_bytes(data[12:20],'big')

class VirtualRadio:
 def __init__(self):
  spec=importlib.util.spec_from_file_location('rf',T/'test-rf-forwarding.py');self.helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.helper)
  self.board_impl=self.helper.Scenario
  self.root=T;self.encoder=T/'encoder';self.enabled=True;self.master,self.slave=pty.openpty()
  os.chown(os.ttyname(self.slave),pwd.getpwnam('mmdvm').pw_uid,grp.getgrnam('dialout').gr_gid);os.chmod(os.ttyname(self.slave),0o660)
  assert not os.path.lexists('/dev/ttyAMA99');Path('/dev/ttyAMA99').symlink_to(os.ttyname(self.slave))
  self.sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);self.sock.bind(('127.0.0.1',62099))
  self.pending=b'';self.mode=0;self.tx=False;self.configured=False;self.authenticated=False;self.registered=False;self.peer=None
  self.uplink=[];self.board=[];self.checks=[];self.downlink=[];self.commands=[];self.processes=[];self.config_count=0;self.error=None;self.stream=0
  self.stopped=threading.Event();self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
 def packet(self,command,payload=b''):
  if command==0x70 and payload==b'\x02':self.config_count+=1;self.mode=0;self.tx=False
  return self.board_impl.packet(self,command,payload)
 def status(self):return self.board_impl.status(self)
 def frame(self,*args,**kwargs):return self.board_impl.frame(self,*args,**kwargs)
 def run(self):
  try:
   while not self.stopped.is_set():self.board_impl.pump(self,.1)
  except Exception as e:self.error=str(e)
 def call(self,slot):
  time.sleep(3.5);before=len(self.board);self.stream+=1;target=91 if slot==1 else 46001
  src=self.helper.BLOCKED;station=self.helper.STATION
  header=self.frame('lc',src,target);voice=self.frame('voice',src,target);end=self.frame('lc',src,target,2)
  def send(seq,flags,raw):
   packet=b'DMRD'+bytes([seq])+src.to_bytes(3,'big')+target.to_bytes(3,'big')+station.to_bytes(4,'big')+bytes([flags|(0x80 if slot==2 else 0)])+struct.pack('<I',0x67210000+self.stream)+raw+b'\0\0'
   self.sock.sendto(packet,self.peer);time.sleep(.075)
  send(0,0x21,header)
  for n in range(12):send(n+1,0x10 if n%6==0 else n%6,voice)
  send(20,0x22,end);time.sleep(1.5)
  assert not self.error,self.error
  return list(self.board[before:]),voice
 def close(self):
  self.stopped.set();self.thread.join(timeout=3);self.sock.close();os.close(self.master);os.close(self.slave);Path('/dev/ttyAMA99').unlink(missing_ok=True)

try:
 assert Path('/etc/dmr-privacy-systemd-selftest-image').is_file(),'Refusing production system'
 assert platform.machine()=='aarch64' and Path('/proc/1/comm').read_text().strip()=='systemd'
 manifest=json.loads((T/'manifest.json').read_text());details['manifest']=manifest
 assert hashlib.sha256(Path(__file__).read_bytes()).hexdigest()==manifest['test_source_sha256']['scripts/privacy-systemd-selftest.py']
 assert hashlib.sha256((T/'test-rf-forwarding.py').read_bytes()).hexdigest()==manifest['test_source_sha256']['scripts/test-rf-forwarding.py']
 for relative,digest in manifest['application_sha256'].items():assert hashlib.sha256((Path('/opt/dmr-dashboard')/relative).read_bytes()).hexdigest()==digest,relative
 for name,digest in manifest['fixture']['binary_sha256'].items():assert hashlib.sha256((T/name).read_bytes()).hexdigest()==digest,name
 assert hashlib.sha256(Path('/usr/local/bin/MMDVM-Host').read_bytes()).hexdigest()==manifest['build']['projects']['host']['sha256']
 checks['actual_arm64_systemd_and_source_hashes']=True
 details['kernel']=platform.release();details['no_default_route']=not command(['ip','route','show','default']).stdout.strip();assert details['no_default_route']
 stage('waiting_for_services');wait(lambda:active('dmr-control') and active('dmr-dashboard') and active('mosquitto'))
 wait(lambda:http_request('/api/health',auth=False)[0]==200)
 run=Path('/run/dmr-privacy-test');run.mkdir(mode=0o755);os.chown(run,pwd.getpwnam('mmdvm').pw_uid,grp.getgrnam('mmdvm').gr_gid)
 radio=VirtualRadio();status,_,_=http_request('/api/privacy',auth=False);assert status==401;checks['private_api_requires_login']=True
 post('/api/bootstrap',{'username':'testadmin','password':'Local-systemd-test-password'})
 status,headers,body=http_request('/api/login',{'username':'testadmin','password':'Local-systemd-test-password'},False);assert status==200
 credentials.update({'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':body['csrf']})
 stage('initial_configuration')
 post('/api/settings',{'callsign':'TEST1','dmr_id':radio.helper.STATION,'network_enabled':True,'master':'127.0.0.1','master_port':62099,'hotspot_password':radio.helper.PASSWORD.decode(),'uart_port':'/dev/ttyAMA99','rf_whitelist_enabled':True,'rf_whitelist_ids':[radio.helper.ALLOWED]})
 wait(lambda:radio.registered and radio.config_count>0 and active('mmdvm-dmr-host'))
 gateway_pid=unit('mmdvm-dmr-gateway');assert int(gateway_pid)>0
 details['initial_plain_calls']=[plaintext(*radio.call(slot),slot) for slot in (1,2)]
 checks['default_plain_actual_host']=True
 stage('enable_key_a');old_pid=unit('mmdvm-dmr-host');count=radio.config_count
 r=privacy(True,A);assert r['host_restarted'];wait(lambda:radio.config_count>count and unit('mmdvm-dmr-host')!=old_pid)
 uid=pwd.getpwnam('mmdvm').pw_uid;assert (ROOT/'RFPrivacy.key').stat().st_uid==uid and (ROOT/'RFPrivacy.key').stat().st_mode&0o7777==0o600
 host_pid=int(unit('mmdvm-dmr-host'));assert Path(f'/proc/{host_pid}/status').read_text().split('Uid:')[1].split()[0]==str(uid)
 assert 'ProtectSystem=strict' in command(['systemctl','cat','dmr-control.service']).stdout
 checks['real_service_user_and_private_key_owner']=True
 calls_a=[]
 for slot in (1,2):calls_a.append(cipher(*radio.call(slot),slot,1))
 details['enabled_calls']=calls_a;checks['actual_service_enable_and_cipher']=True
 old_pid=unit('mmdvm-dmr-host');old_key=(ROOT/'RFPrivacy.key').read_bytes();r=privacy(True)
 assert r.get('unchanged') and unit('mmdvm-dmr-host')==old_pid and (ROOT/'RFPrivacy.key').read_bytes()==old_key;checks['blank_noop_keeps_running_pid']=True
 stage('change_key_id');count=radio.config_count;r=privacy(True,key_id=255);assert r['host_restarted'];wait(lambda:radio.config_count>count)
 assert (ROOT/'RFPrivacy.key').read_bytes()[9:]==A
 calls_a.append(cipher(*radio.call(1),1,255));checks['blank_key_id_change_restarts_and_works']=True
 stage('rotate_key_b');count=radio.config_count;privacy(True,B,255);wait(lambda:radio.config_count>count)
 details['rotated_calls']=[cipher(*radio.call(slot),slot,255,True) for slot in (1,2)];checks['real_key_rotation_old_key_cannot_decrypt']=True
 old_pid=unit('mmdvm-dmr-host');old_key=(ROOT/'RFPrivacy.key').read_bytes();post('/api/settings',{'ui_language':'en','oled_pixel_shift':False})
 assert unit('mmdvm-dmr-host')==old_pid and unit('mmdvm-dmr-gateway')==gateway_pid and (ROOT/'RFPrivacy.key').read_bytes()==old_key
 checks['nonradio_save_preserves_key_and_running_services']=True
 stage('disable_delete_and_inactive');count=radio.config_count;privacy(False,key_id=255);wait(lambda:radio.config_count>count)
 assert (ROOT/'RFPrivacy.key').read_bytes()==old_key
 details['disabled_plain_calls']=[plaintext(*radio.call(slot),slot) for slot in (1,2)]
 used=ledger();privacy(False,key_id=255,delete=True);assert not (ROOT/'RFPrivacy.key').exists() and ledger()==used
 checks['disable_and_explicit_delete_keep_mi_journal']=True
 command(['systemctl','stop','mmdvm-dmr-host.service']);r=privacy(True,A)
 assert not r['host_restarted'] and not active('mmdvm-dmr-host');checks['inactive_service_not_resumed_by_key_save']=True
 count=radio.config_count;command(['systemctl','start','mmdvm-dmr-host.service']);wait(lambda:radio.config_count>count)
 calls_a.append(cipher(*radio.call(1),1,1));assert ledger()>used;checks['readding_old_key_keeps_sequence']=True
 stage('failed_start_rolls_back');old=snapshots();flag=Path('/run/dmr-privacy-test/fail-next');flag.touch();count=radio.config_count
 code,_,body=http_request('/api/privacy',{'enabled':True,'key_id':255,'key_hex':B.hex()});assert code==400 and '恢复' in body['error'];wait(lambda:radio.config_count>count and active('mmdvm-dmr-host'))
 assert snapshots()==old and not (ROOT/'.RFPrivacy.pending').exists();calls_a.append(cipher(*radio.call(2),2,1));checks['actual_start_failure_restores_previous_key']=True
 stage('kill_controller_after_key_rename');old=snapshots();old_control=unit('dmr-control');count=radio.config_count
 pause=Path('/run/dmr-control/privacy-test-pause');paused=Path('/run/dmr-control/privacy-test-paused');pause.touch();reply=[]
 def in_flight():
  try:reply.append(http_request('/api/privacy',{'enabled':True,'key_id':255,'key_hex':B.hex()})[0])
  except Exception:reply.append('connection_closed')
 worker=threading.Thread(target=in_flight,daemon=True);worker.start();wait(paused.exists)
 assert (ROOT/'.RFPrivacy.pending').exists() and (ROOT/'RFPrivacy.key').read_bytes()!=old['RFPrivacy.key'] and not active('mmdvm-dmr-host')
 rejected=command(['systemctl','start','mmdvm-dmr-host.service'],False)
 wait(lambda:unit('mmdvm-dmr-host','ExecMainStatus')=='1' and not active('mmdvm-dmr-host'))
 guard_log=command(['journalctl','-u','mmdvm-dmr-host.service','--no-pager','-o','cat']).stdout
 assert 'transaction pending; Host startup blocked' in guard_log and radio.config_count==count
 details['guard_start_job_returncode']=rejected.returncode;details['guard_process_exit_status']=1
 checks['pending_transaction_blocks_real_host_service']=True
 pause.unlink();command(['systemctl','kill','--kill-whom=main','--signal=SIGKILL','dmr-control.service'])
 wait(lambda:unit('dmr-control') not in ('0',old_control) and not (ROOT/'.RFPrivacy.pending').exists() and active('mmdvm-dmr-host'),120)
 wait(lambda:http_request('/api/privacy')[0]==200);wait(lambda:radio.config_count>count);worker.join(timeout=5)
 assert reply==[503],reply
 checks['interrupted_rpc_is_service_unavailable']=True
 assert snapshots()==old;calls_a.append(cipher(*radio.call(1),1,1));checks['controller_crash_auto_recovers_partial_key_and_host']=True
 details['interrupted_http_result']=reply;details['key_a_calls']=calls_a
 assert len({x['mi'] for x in calls_a})==len(calls_a);checks['key_a_mi_not_reused_across_restarts_and_recovery']=True
 assert unit('mmdvm-dmr-gateway')==gateway_pid;checks['gateway_not_restarted_by_key_operations']=True
 journal=command(['journalctl','-u','dmr-control.service','-u','mmdvm-dmr-host.service','--no-pager','-o','cat'],timeout=60).stdout
 assert A.hex() not in journal and B.hex() not in journal;checks['service_logs_do_not_contain_keys']=True
 details['service_invocations']={name:unit(name,'InvocationID') for name in ('dmr-control','mmdvm-dmr-host','mmdvm-dmr-gateway')}
except Exception as error:
 failure=type(error).__name__+': '+str(error);traceback.print_exc()
finally:
 try:
  for name in ('mmdvm-dmr-host','mmdvm-dmr-gateway'):command(['systemctl','stop',name+'.service'],False,30)
  if radio:radio.close()
 except Exception:pass
 result={'passed':failure is None and all(checks.values()),'checks':checks,'details':details,'error':failure,'physical_radio_accessed':False,'real_brandmeister_accessed':False,'real_power_cut_tested':False,'environment':'ARM64 QEMU raspi4b compatibility VM; real systemd, restricted controller, mmdvm service user, local PTY board and authenticated fake master; not Pi 5 hardware'}
 Path('/run/dmr-privacy-systemd-result.json').write_text(json.dumps(result,indent=2)+'\n');print('DMR_PRIVACY_SYSTEMD_RESULT='+json.dumps(result,separators=(',',':')),flush=True)
raise SystemExit(0 if result['passed'] else 1)
