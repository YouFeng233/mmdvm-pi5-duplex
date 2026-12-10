#!/usr/bin/python3
"""Actual recorder/NFS/Web reboot, explicit disposable ARM64 TAP guest only."""
import hashlib,http.client,io,json,os,platform,runpy,socket,sqlite3,struct,subprocess,sys,time,wave
from pathlib import Path
sys.path.insert(0,'/opt/dmr-dashboard')
def authorized_guest():
 return (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64' and 'dmr.nfs_queue_test=1' in Path('/proc/cmdline').read_text()
  and all(Path('/etc/'+name).is_file() for name in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-recording-selftest-image','dmr-nfs-probe-image','dmr-nfs-queue-selftest-image'))
  and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
if __name__=='__main__' and not authorized_guest():
 raise SystemExit('Requires an explicitly marked disposable ARM64 NFS queue guest')
import pwd
helpers=runpy.run_path('/usr/local/lib/dmr-power-boot-helpers.py',run_name='helpers')
api=helpers['api'];wait=helpers['wait'];health=helpers['health'];checks={}
ROOT=Path('/var/lib/dmr-nfs-queue-selftest');NAS=Path('/mnt/nas/dmr-recordings')
SOURCE='10.77.0.1:/dmr'
def require(name,value):
 checks[name]=bool(value);print('DMR_NFS_QUEUE_CHECK='+json.dumps({name:bool(value)}),flush=True)
 if not value:raise RuntimeError(name)
def command(*args,timeout=45):return subprocess.check_output(args,text=True,stderr=subprocess.STDOUT,timeout=timeout).strip()
def live(credentials):return api('/api/recordings/status',credentials=credentials)[2]
def items(credentials):return api('/api/recordings',credentials=credentials)[2].get('items',[])
def login():
 status,headers,body=api('/api/login',{'username':'synthetic_nfs_queue','password':'SYNTHETIC-NFS-queue-reboot-password'})
 require('admin_login',status==200)
 return {'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':body['csrf']}
def network():
 for module in ('usbnet','cdc_ether'):command('modprobe',module)
 def matches(p):
  device=(p/'device').resolve()
  for a in (device,*device.parents):
   try:
    if (a/'idVendor').read_text().strip()=='0525' and (a/'idProduct').read_text().strip()=='a4a2' and (a/'manufacturer').read_text().strip()=='QEMU':return True
   except FileNotFoundError:pass
  return False
 def found():
  values=[p for p in Path('/sys/class/net').iterdir() if matches(p)]
  return values[0] if len(values)==1 else None
 p=wait(found,60);driver=(p/'device/driver').resolve().name
 require('isolated_qemu_usb_driver',driver in ('cdc_ether','rndis_host'))
 command('ip','link','set','dev',p.name,'address','52:54:00:12:34:77')
 command('ip','link','set','dev',p.name,'up')
 command('ip','address','replace','10.77.0.2/32','dev',p.name)
 command('ip','route','replace','10.77.0.1/32','dev',p.name,'src','10.77.0.2')
 routes=json.loads(command('ip','-j','route','show'))
 require('only_nfs_host_route_without_default',all(v.get('dst')!='default' for v in routes) and any(v.get('dst')=='10.77.0.1' for v in routes))
def control(action='state'):
 c=http.client.HTTPConnection('10.77.0.1',33001,timeout=10)
 try:
  c.request('GET' if action=='state' else 'POST','/'+action,headers={'X-DMR-VM-Test':'isolated-nfs-queue-v1'})
  response=c.getresponse();value=json.loads(response.read(1024))
  if response.status!=200:raise RuntimeError('Isolated NFS host control rejected')
  return value
 finally:c.close()
def audio(identifier,credentials):
 c=http.client.HTTPConnection('127.0.0.1',8080,timeout=60)
 try:
  c.request('GET','/api/recordings/'+identifier+'/audio.wav',headers=credentials)
  response=c.getresponse();data=response.read(50000)
  require('authenticated_pcm_wav_readable',response.status==200)
  with wave.open(io.BytesIO(data)) as w:
   require('two_point_four_second_non_silent_pcm',(w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes())==(1,2,8000,19200) and w.readframes(19200)!=bytes(38400))
  return hashlib.sha256(data).hexdigest()
 finally:c.close()
def queue_snapshot():
 with sqlite3.connect('file:/var/lib/dmr-recordings/index.sqlite3?mode=ro',uri=True) as db:
  return {identifier:{'payload_sha256':hashlib.sha256(payload.encode()).hexdigest(),'failures':failures,'state':state}
          for identifier,payload,failures,state in db.execute('SELECT id,payload,failures,state FROM recording_archives')}
def metadata():
 with sqlite3.connect('file:/var/lib/dmr-recordings/index.sqlite3?mode=ro',uri=True) as db:
  return {identifier:json.loads(meta) for identifier,meta in db.execute('SELECT id,metadata FROM recordings')}
def send_synthetic(offset):
 signals=json.loads(Path('/usr/local/lib/dmr-recording-test-data/recording-signals.json').read_text())['cases']
 frames=Path('/usr/local/lib/dmr-recording-test-data/synthetic-voice.ambe').read_bytes()
 require('only_fixed_synthetic_vectors',len(frames)==1080)
 # Precompute before PTT: Python formatting and translation warm-up must
 # not create an artificial on-air silence inside the synthetic transmission.
 def build(slot,n,kind,voice=None):
  flags=(128 if slot==2 else 0)|{'header':33,'end':34,'voice':1}[kind]
  burst=voice if voice is not None else bytes.fromhex(signals['group' if kind=='header' else 'end'])
  data=b'DMRD'+bytes([n])+(1000001).to_bytes(3,'big')+(9).to_bytes(3,'big')+bytes(4)+bytes([flags])+(offset+slot).to_bytes(4,'big')+burst+bytes(2)
  ports=(62032,62031) if slot==1 else (62031,62032)
  udp=struct.pack('!HHHH',*ports,8+len(data),0)+data
  ip=struct.pack('!BBHHHBBH4s4s',0x45,0,20+len(udp),0,0,64,17,0,socket.inet_aton('127.0.0.1'),socket.inet_aton('127.0.0.1'))
  return ip+udp,ports[1]
 groups=[([build(slot,0,'header') for slot in (1,2)],.1)]
 for n in range(40):
  bits=''.join(format(x,'08b') for x in frames[n*27:n*27+27])
  voice=bytearray(int(bits[:108]+'0'*48+bits[108:],2).to_bytes(33,'big'))
  emb=bytes.fromhex(signals['emb']['16'])
  for index,mask in ((13,15),(14,240),(18,15),(19,240)):voice[index]=(voice[index]&~mask)|(emb[index]&mask)
  groups.append(([build(slot,n+1,'voice',voice) for slot in (1,2)],.06))
 groups.append(([build(slot,41,'end') for slot in (1,2)],0))
 count=0;previous=None;maximum=0
 with socket.socket(socket.AF_INET,socket.SOCK_RAW,socket.IPPROTO_RAW) as sock:
  deadline=time.monotonic()
  for packets,delay in groups:
   for packet,port in packets:
    now=time.monotonic()
    if previous is not None:maximum=max(maximum,now-previous)
    previous=now;sock.sendto(packet,('127.0.0.1',port));count+=1
   deadline+=delay
   remaining=deadline-time.monotonic()
   if remaining>0:time.sleep(remaining)
 print('DMR_NFS_QUEUE_EMITTER='+json.dumps({'packets':count,'max_gap_seconds':maximum,'stream_offset':offset}),flush=True)
 require('synthetic_emitter_no_ptt_idle_gap',count==84 and maximum<1.5)
def checkpoint_write(value):
 temp=ROOT/'checkpoint.part'
 with temp.open('w') as f:json.dump(value,f);f.flush();os.fsync(f.fileno())
 temp.chmod(0o600);os.replace(temp,ROOT/'checkpoint.json')
 fd=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY)
 try:os.fsync(fd)
 finally:os.close(fd)
def assert_remote(credentials):
 local=metadata();remote={}
 for identifier,m in local.items():
  date=__import__('datetime').datetime.fromtimestamp(m['created'],__import__('datetime').timezone.utc).strftime('%Y-%m-%d')
  base=NAS/date/(m['owner']+'-'+identifier)
  wav=base.with_suffix('.wav');meta=base.with_suffix('.json')
  require('remote_wav_hash_'+identifier,hashlib.sha256(wav.read_bytes()).hexdigest()==m['wav_sha256'])
  require('remote_metadata_matches_'+identifier,json.loads(meta.read_text())==m)
  remote[identifier]=wav.stat().st_ino
 require('no_duplicate_remote_files_or_parts',len(list(NAS.rglob('*.wav')))==len(local) and len(list(NAS.rglob('*.json')))==len(local) and not list(NAS.rglob('*.part')))
 return remote
def unit_identity():
 pid=command('systemctl','show','dmr-recording','--property=MainPID','--value')
 status=dict(line.split(':',1) for line in Path('/proc/'+pid+'/status').read_text().splitlines() if ':' in line)
 require('real_recorder_dedicated_nonroot_uid',int(status['Uid'].split()[0])==pwd.getpwnam('dmr-recorder').pw_uid!=0)
 require('real_recorder_capability_only_net_raw',int(status['CapEff'].strip(),16)==1<<13)
 require('recorder_excluded_from_privileged_web_group',pwd.getpwnam('dmr-dashboard').pw_gid not in map(int,status['Groups'].split()))
def main():
 require('marked_disposable_arm64_null_guest_only',authorized_guest())
 network();require('isolated_host_nfs_running',control()['paused'] is False)
 NAS.mkdir(parents=True,exist_ok=True)
 require('nfs_initially_unmounted_and_local_empty',not os.path.ismount(NAS) and not list(NAS.iterdir()))
 wait(health);ROOT.mkdir(mode=0o700,exist_ok=True)
 checkpoint=ROOT/'checkpoint.json'
 if not checkpoint.exists():
  require('bootstrap_test_admin',api('/api/bootstrap',{'username':'synthetic_nfs_queue','password':'SYNTHETIC-NFS-queue-reboot-password'})[0]==200)
  credentials=login()
  require('install_real_recording_component',subprocess.run([sys.executable,'-B','/usr/local/lib/dmr-install-recording-component.py']).returncode==0)
  wait(lambda:api('/api/recording/settings',credentials=credentials)[2].get('ready'))
  config={'enabled':True,'retention_days':0,'nfs_enabled':True,'nfs_source':SOURCE,'nfs_directory':str(NAS),
          'channels':[{'slot':1,'target':9,'private':False,'direction':'RF'},{'slot':2,'target':9,'private':False,'direction':'NET'}]}
  status,_,body=api('/api/recording/settings',config,credentials)
  require('admin_enables_only_authorized_two_slot_recording_and_nfs',status==200 and body.get('ok') is True)
  wait(lambda:live(credentials).get('ready') is True);unit_identity();send_synthetic(0)
  wait(lambda:len(items(credentials))==2)
  rows=items(credentials)
  require('separate_two_slots_not_duplicated',{(i['slot'],i['direction'],i['archive']) for i in rows}=={(1,'RF','pending'),(2,'NET','pending')})
  hashes={i['id']:audio(i['id'],credentials) for i in rows}
  def durable():
   q=queue_snapshot()
   return q if len(q)==2 and all(v['state']=='pending' and v['failures']>=1 for v in q.values()) else None
  queue=wait(durable)
  require('real_local_sqlite_queue_pending_without_nas',True)
  require('no_unmounted_local_fallback_written',not list(NAS.iterdir()))
  require('netdata_enabled_in_combined_test',command('systemctl','is-enabled','netdata') in ('enabled','enabled-runtime') and command('systemctl','is-active','netdata')=='active')
  for approved_attempt in range(1,4):
   wait(lambda:api('/api/power',credentials=credentials)[2].get('can_prepare'))
   deadline=time.monotonic()+180
   while True:
    status,_,prepared=api('/api/power/prepare',{},credentials)
    if status==200 and prepared.get('confirmation'):break
    message=str(prepared.get('error',''))
    print('DMR_NFS_QUEUE_PREPARE='+json.dumps({'status':status,'error':message}),flush=True)
    if status!=400 or not any(word in message for word in ('等待','忙','空闲','稍后','未确认','busy')) or time.monotonic()>=deadline:raise RuntimeError('Unexpected prepare rejection')
    time.sleep(2)
   require('web_reboot_confirmation_prepared',True)
   prior={'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'receipt':prepared['receipt'],
          'config_sha256':helpers['config_hash'](),'credentials_sha256':helpers['credentials_hash'](),
          'wav_sha256':hashes,'queue':queue,'checks':checks}
   checkpoint_write(prior)
   # Preparation is not a lease on a background writer. Only repeat a
   # definite busy rejection while the authenticated receipt proves PREPARED.
   # A transport failure or QUEUED/REBOOTING state must never submit again.
   deadline=time.monotonic()+45
   while True:
    status,_,accepted=api('/api/power/reboot',{'confirmation':prepared['confirmation']},credentials)
    if status==200 and accepted.get('accepted') is True:break
    message=str(accepted.get('error',''))
    observed=api('/api/power/recovery',{'receipt':prior['receipt']})[2]
    print('DMR_NFS_QUEUE_SUBMISSION='+json.dumps({'status':status,'error':message,'phase':observed.get('phase')}),flush=True)
    if observed.get('phase') in ('queued','rebooting'):break
    if status!=400 or observed.get('phase')!='prepared' or not any(word in message for word in ('等待','忙','空闲','稍后','未确认','busy')) or time.monotonic()>=deadline:
     raise RuntimeError('Confirmed reboot submission rejected: '+str(status)+' '+message)
    time.sleep(1)
   require('confirmed_web_reboot_accepted',True)
   prior['checks']=dict(checks);checkpoint_write(prior)
   print('DMR_NFS_QUEUE_STAGE=confirmed_web_reboot_requested',flush=True)
   deadline=time.monotonic()+180
   while time.monotonic()<deadline:
    time.sleep(2)
    try:observed=api('/api/power/recovery',{'receipt':prior['receipt']})[2]
    except (OSError,ValueError,http.client.HTTPException):continue # Expected while shutdown closes HTTP.
    if observed.get('phase')=='failed':
     invocation=command('systemctl','show','dmr-system-reboot','--property=InvocationID','--value')
     journal=command('journalctl','--no-pager','-o','cat','_SYSTEMD_INVOCATION_ID='+invocation,timeout=10)
     require('reconfirm_only_proved_preflight_rejection',command('systemctl','show','dmr-system-reboot','--property=ActiveState','--value')=='failed'
             and 'Reboot preflight radio checks=' in journal)
     print('DMR_NFS_QUEUE_PREFLIGHT_REJECTED='+json.dumps({'attempt':approved_attempt,'checks':[line for line in journal.splitlines() if 'Reboot preflight radio checks=' in line]}),flush=True)
     break
   else:raise RuntimeError('Confirmed kernel reboot did not end first boot')
  raise RuntimeError('All confirmed attempts were explicitly rejected in preflight')
 prior=json.loads(checkpoint.read_text());checks.update(prior['checks'])
 require('actual_kernel_boot_id_changed',Path('/proc/sys/kernel/random/boot_id').read_text().strip()!=prior['boot_id'])
 def recovered():
  status,_,body=api('/api/power/recovery',{'receipt':prior['receipt']})
  print('DMR_NFS_QUEUE_RECOVERY='+json.dumps({'status':status,'phase':body.get('phase'),'checks':body.get('checks')}),flush=True)
  return status==200 and body.get('phase')=='recovered' and body.get('boot_changed') and body.get('services_restored')
 require('recovery_receipt_proves_services_restored',wait(recovered))
 credentials=login();wait(lambda:live(credentials).get('ready') is True);unit_identity()
 require('admin_and_config_survive',helpers['credentials_hash']()==prior['credentials_sha256'] and helpers['config_hash']()==prior['config_sha256'])
 rows=items(credentials)
 require('original_pending_calls_survive_reboot',len(rows)==2 and {i['id'] for i in rows}==set(prior['wav_sha256']) and all(i['archive']=='pending' for i in rows))
 q=queue_snapshot()
 require('real_queue_payloads_survive_reboot',set(q)==set(prior['queue']) and all(q[k]['payload_sha256']==prior['queue'][k]['payload_sha256'] and q[k]['state']=='pending' for k in q))
 for i in rows:require('wav_survives_'+i['id'],audio(i['id'],credentials)==prior['wav_sha256'][i['id']])
 for unit in ('dmr-dashboard','dmr-control','mmdvm-dmr-host','mmdvm-dmr-gateway','netdata','dmr-recording'):
  require(unit+'_restored',command('systemctl','is-active',unit)=='active')
 require('controller_no_unexpected_restarts',command('systemctl','show','dmr-control','--property=NRestarts','--value')=='0')
 command('mount','-t','nfs','-o','vers=4.1,proto=tcp,port=2049,hard,timeo=10,retrans=1,retry=0',SOURCE,str(NAS),timeout=60)
 from dmr_dashboard.recording_nfs import mounted_nfs
 require('real_kernel_nfs4_mounted_after_pending_recovery',mounted_nfs(str(NAS),SOURCE)['kind']=='nfs4')
 wait(lambda:live(credentials).get('pending_archive')==0 and live(credentials).get('archive_worker',{}).get('busy') is False,420)
 require('real_nonroot_unit_backfills_preserved_queue',all(i['archive']=='archived' for i in items(credentials)))
 inodes=assert_remote(credentials)
 require('host_nfs_pause_acknowledged',control('pause')['paused'] is True)
 send_synthetic(100)
 wait(lambda:len(items(credentials))==4 and live(credentials).get('archive_worker',{}).get('busy') is True,90)
 state=live(credentials)
 require('nfs_outage_keeps_capture_and_writer_ready',state.get('ready') is True and state.get('capture_ready') is True)
 require('nfs_write_busy_blocks_power_readiness',state.get('busy_io') is True and api('/api/power',credentials=credentials)[2].get('can_prepare') is False)
 status,_,value=api('/api/power/prepare',{},credentials)
 require('web_reboot_prepare_rejected_during_nfs_write',status in (400,409,503) and not value.get('confirmation'))
 for i in items(credentials):audio(i['id'],credentials)
 require('web_health_and_local_playback_survive_nfs_outage',health())
 require('host_nfs_resume_acknowledged',control('resume')['paused'] is False)
 wait(lambda:live(credentials).get('pending_archive')==0 and live(credentials).get('archive_worker',{}).get('busy') is False,420)
 require('actual_arm_unit_auto_backfills_after_nas_returns',len(items(credentials))==4 and all(i['archive']=='archived' for i in items(credentials)))
 new_inodes=assert_remote(credentials)
 require('already_archived_wavs_not_rewritten',all(new_inodes[k]==v for k,v in inodes.items()))
 state=live(credentials)
 print('DMR_NFS_QUEUE_RESOURCES='+command('systemctl','show','dmr-recording','--property=MemoryCurrent,MemoryPeak,CPUUsageNSec,TasksCurrent,NRestarts'),flush=True)
 print('DMR_NFS_QUEUE_CAPTURE='+json.dumps({k:state.get(k) for k in ('application_queue_drops','kernel_packet_statistics','archive_worker')}),flush=True)
 require('kernel_tap_reports_available_fixture_statistics',isinstance(state.get('kernel_packet_statistics'),dict))
 require('synthetic_recording_path_no_reported_drops',state['application_queue_drops']==0 and state['kernel_packet_statistics']['dropped_packets']==0)
 command('umount',str(NAS));require('underlying_local_nfs_directory_still_empty',not list(NAS.iterdir()))
 report={'passed':all(checks.values()),'checks':checks,'scope':'Real ARM64 kernel/systemd recording unit, synthetic two-slot DMR, authenticated Web kernel reboot, durable archive queue and isolated NFS outage; not physical Pi5 RF or intelligible handset speech',
         'archive_queue_kernel_reboot_tested':True,'enabled_netdata_restored':True,'physical_hotspot_changed':False}
 (ROOT/'result.json').write_text(json.dumps(report))
 print('DMR_NFS_QUEUE_VM_SELFTEST='+json.dumps(report),flush=True)
 subprocess.run(['systemctl','poweroff','--no-block'],check=True)
if __name__=='__main__':
 try:main()
 except Exception as error:
  print('DMR_NFS_QUEUE_VM_SELFTEST='+json.dumps({'passed':False,'checks':checks,'error':type(error).__name__+': '+str(error)}),flush=True)
  try:
   if 'dmr.nfs_queue_test=1' in Path('/proc/cmdline').read_text():control('resume')
   print('DMR_NFS_QUEUE_UNITS='+command('systemctl','show','dmr-recording','dmr-recording-prepare','dmr-control','netdata','--property=Id,ActiveState,SubState,NRestarts'),flush=True)
   print('DMR_NFS_QUEUE_JOURNAL='+command('journalctl','--no-pager','-n','70','-u','dmr-recording','-u','dmr-recording-prepare','-u','dmr-control','-u','dmr-system-reboot',timeout=10)[-18000:],flush=True)
  except Exception as diagnostic:print('DMR_NFS_QUEUE_DIAGNOSTIC_ERROR='+type(diagnostic).__name__,flush=True)
  finally:subprocess.run(['systemctl','poweroff','--no-block'],timeout=8)
  raise SystemExit(1)
