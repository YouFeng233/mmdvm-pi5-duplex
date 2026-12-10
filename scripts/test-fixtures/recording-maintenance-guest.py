#!/usr/bin/python3
"""Real frozen updater and systemd; disposable, NIC-less synthetic guest only."""
import faulthandler,hashlib,json,os,platform,re,runpy,shutil,subprocess,sys,time
from pathlib import Path
def authorized_guest():
 return (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
  and 'dmr.recording_maintenance_test=1' in Path('/proc/cmdline').read_text()
  and set(os.listdir('/sys/class/net'))=={'lo'}
  and all(Path('/etc/'+x).is_file() for x in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-recording-selftest-image'))
  and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
if __name__=='__main__' and not authorized_guest():
 raise SystemExit('Requires an explicitly marked disposable ARM64 maintenance guest')
sys.path.insert(0,'/opt/dmr-dashboard')
ROOT=Path('/run/dmr-maintenance-selftest');checks={}
helpers=runpy.run_path('/usr/local/lib/dmr-power-boot-helpers.py',run_name='helpers')
record=runpy.run_path('/usr/local/lib/dmr-recording-boot-helpers.py',run_name='helpers')
api=helpers['api'];wait=helpers['wait']
def require(name,value):
 checks[name]=bool(value);print('DMR_MAINTENANCE_CHECK='+json.dumps({name:bool(value)}),flush=True)
 if not value:raise RuntimeError(name)
def command(*args):return subprocess.check_output(args,text=True,stderr=subprocess.STDOUT,timeout=120).strip()
def radio():
 return {u:command('systemctl','show',u,'--property=MainPID,InvocationID,NRestarts') for u in ('mmdvm-dmr-host','mmdvm-dmr-gateway')}
def data():
 return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('/var/lib/dmr-recordings').rglob('*') if p.suffix in ('.wav','.json')}
def diagnose():
 script="""import json,sys
sys.path.insert(0,'/usr/lib/dmr-updater')
from dmr_dashboard.update_worker import UpdateWorker,MANAGED,BACKGROUND,coordinated
from dmr_dashboard.native_update import layout_ready
w=UpdateWorker();out={'native_layout_ready':layout_ready(),'frozen_module':__import__('dmr_dashboard.update_worker',fromlist=['x']).__file__}
try:
 out['services']={u:w.services.state(u) for u in (*MANAGED,*BACKGROUND)}
 capabilities=w.probe();out['coordinated']=coordinated(capabilities)
 out['capabilities']={k:capabilities.get(k) for k in ('ok','configuration_lock_schema','update_write_guard_schema','remote_configuration_lock_schema','remote_write_guard_schema','application_version')}
 with w.recording.guard():out['recording_snapshot']=w.recording.snapshot()
except Exception as error:
 out['error']=type(error).__name__+': '+str(error)[:500];out['error_type']=type(error).__name__;out['lock_name']=getattr(error,'lock_name',None)
print(json.dumps(out))
"""
 value=json.loads(command('/usr/bin/python3','-B','-c',script))
 print('DMR_MAINTENANCE_DIAGNOSTIC='+json.dumps(value),flush=True)
 return value

def actual_start_counter():
 # Standalone backend test after the unmodified-unit application transactions.
 # A temporary holder keeps the stopped oneshot loaded, preserving its counter.
 unit='dmr-ids-refresh.service';holder='dmr-maintenance-limit-holder.target'
 dropin=Path('/run/systemd/system')/(unit+'.d')
 target=Path('/run/systemd/system')/holder
 permit=Path('/run/dmr-maintenance-limit-permit');created=[]
 require('counter_fixture_paths_are_unused',not dropin.exists() and not target.exists() and not permit.exists())
 require('identity_refresh_inactive_before_counter_test',command('systemctl','show',unit,'--property=ActiveState','--value')=='inactive')
 def stopped(label):
  raw=command('systemctl','show',unit,'--property=ActiveState,SubState,MainPID,ControlPID')
  state=dict(line.split('=',1) for line in raw.splitlines() if '=' in line)
  print('DMR_MAINTENANCE_COUNTER_STOPPED='+json.dumps(state),flush=True)
  quiet=(state.get('ActiveState'),state.get('SubState')) in (('inactive','dead'),('failed','failed'))
  require(label,quiet and state.get('MainPID')=='0' and state.get('ControlPID')=='0')
 dropin.mkdir(mode=0o755)
 try:
  override=dropin/'90-dmr-maintenance-test.conf'
  with override.open('x') as f:f.write('[Unit]\nStartLimitIntervalSec=120\nStartLimitBurst=2\n[Service]\nExecStart=\nExecStart=/usr/bin/test -f /run/dmr-maintenance-limit-permit\n')
  created.append(override)
  with target.open('x') as f:f.write('[Unit]\nDescription=Disposable maintenance counter reference\nWants=dmr-ids-refresh.service\n')
  created.append(target);command('systemctl','daemon-reload');command('systemctl','start',holder)
  blocked_without_execution=False
  for _ in range(3):
   before_exec=command('systemctl','show',unit,'--property=ExecStart','--value')
   result=subprocess.run(['systemctl','start',unit],capture_output=True,text=True,timeout=30)
   after_exec=command('systemctl','show',unit,'--property=ExecStart','--value')
   prior=re.search(r'pid=([0-9]+)',before_exec)
   blocked_without_execution=blocked_without_execution or bool(prior and int(prior[1])>0 and before_exec==after_exec)
   require('counter_fixture_expected_start_failure',result.returncode!=0)
  require('real_start_limit_hit_observed',blocked_without_execution)
  print('DMR_MAINTENANCE_COUNTER_PREVIOUS_RESULT='+command('systemctl','show',unit,'--property=Result','--value'),flush=True)
  command('systemctl','stop',unit)
  stopped('stopped_counter_unit_has_no_processes')
  with permit.open('xb') as f:f.write(b'Disposable VM permission\n')
  created.append(permit)
  blocked=subprocess.run(['systemctl','start',unit],capture_output=True,text=True,timeout=30)
  require('valid_command_still_blocked_by_retained_counter',blocked.returncode!=0)
  command('systemctl','stop',unit)
  stopped('counter_unit_quiescent_before_fixed_backend')
  script="""import json,subprocess,sys
sys.path.insert(0,'/usr/lib/dmr-updater')
from dmr_dashboard.update_worker import SystemdServices
calls=[];pinned=[]
def run(args,**options):
 pinned.append(bool(subprocess.check_output(['systemctl','show','dmr-ids-refresh.service','--property=Refs','--value'],text=True).strip()))
 calls.append(args);return subprocess.run(args,**options)
SystemdServices(run).start(('dmr-ids-refresh.service',))
print(json.dumps({'calls':calls,'pinned':pinned}))
"""
  result=json.loads(command('/usr/bin/python3','-B','-c',script));calls=result['calls']
  print('DMR_MAINTENANCE_COUNTER_CALLS='+json.dumps(calls),flush=True)
  require('frozen_backend_recovers_retained_counter',[c[1] for c in calls]==['reset-failed','start'])
  require('real_bus_reference_held_across_reset_and_start',result['pinned']==[True,True])
  require('real_bus_reference_released_after_start',not command('systemctl','show',unit,'--property=Refs','--value'))
  require('counter_unit_succeeds_after_fixed_retry',command('systemctl','show',unit,'--property=Result','--value')=='success')
 finally:
  subprocess.run(['systemctl','stop',holder,unit],capture_output=True,timeout=30)
  for path in reversed(created):path.unlink()
  dropin.rmdir();command('systemctl','daemon-reload')
 require('counter_fixture_override_removed',not dropin.exists() and not target.exists() and not permit.exists())

def main():
 require('marked_nicless_null_guest',authorized_guest())
 faulthandler.dump_traceback_later(120,repeat=True)
 ROOT.mkdir(mode=0o700)
 wait(helpers['health'])
 require('synthetic_admin',api('/api/bootstrap',{'username':'synthetic_recorder','password':'SYNTHETIC-VM-recording-password'})[0]==200)
 credentials=record['login']();original=radio()
 command('/usr/bin/python3','-B','/usr/local/lib/dmr-install-recording-component.py')
 wait(lambda:record['ready'](credentials,False))
 config={'enabled':True,'retention_days':0,'nfs_enabled':True,'nfs_source':'10.77.0.1:/dmr','nfs_directory':'/mnt/nas/dmr-recordings','channels':[{'slot':1,'target':9,'private':False,'direction':'RF'},{'slot':2,'target':9,'private':False,'direction':'NET'}]}
 require('enable_authorized_synthetic_channels',api('/api/recording/settings',config,credentials)[0]==200)
 wait(lambda:record['ready'](credentials,True));record['send_synthetic']()
 def pending():
  s=api('/api/recordings/status',credentials=credentials)[2]
  return s.get('pending_archive')==2 and s.get('active_writers')==0 and s.get('queued_frames')==0 and s.get('busy_io') is False
 wait(pending);rows=api('/api/recordings',credentials=credentials)[2]['items']
 require('two_playable_completed_wav',len(rows)==2 and all(record['audio'](x['id'],credentials) for x in rows))
 before=data();require('radio_unchanged_during_recording',radio()==original)
 def admission_ready():
  value=diagnose()
  if value.get('error_type')=='MaintenanceBusy' and value.get('lock_name')=='dmr-recording-writes.lock':return False
  if value.get('error_type')=='RecordingBusy':return False
  if value.get('error'):raise RuntimeError('Unexpected recording admission: '+value['error'])
  return value.get('native_layout_ready') is True and value.get('coordinated') is True and value.get('recording_snapshot') is not None
 require('frozen_read_only_admission_probe',wait(admission_ready,90))
 from dmr_dashboard import update_bundle as bundles
 from dmr_dashboard.device_profile import inventory
 app=Path('/opt/dmr-dashboard/dmr_dashboard');profile=json.loads((app/'software.json').read_text())
 core=ROOT/'core';core.mkdir();projects={}
 for name,entry in profile['components'].items():
  shutil.copyfile(app/'native'/name,core/name)
  require('verified_baseline_core_'+name,hashlib.sha256((core/name).read_bytes()).hexdigest()==entry['sha256'])
  projects[name]={'binary':name,**entry}
 require('complete_baseline_core_pair',set(projects)=={'MMDVM-Host','DMRGateway'})
 (core/'build-result.json').write_text(json.dumps({'projects':projects}))
 key=ROOT/'synthetic-private.pem';command('openssl','genpkey','-algorithm','ED25519','-out',str(key));key.chmod(0o600)
 public=ROOT/'synthetic-public.der';command('openssl','pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public))
 # Test trust is confined to the explicitly marked disposable clone.
 trust=Path('/etc/dmr-updates');(trust/'release-ed25519.der').write_bytes(public.read_bytes())
 (trust/'bootstrap.json').write_text(json.dumps({'schema':1,'product':bundles.PRODUCT,'key_id':bundles._public_key(public.read_bytes()),'minimum_sequence':0}))
 floor=bundles._load_trust(Path('/'))[2];device=inventory()
 target={k:device[k] for k in ('architecture','os_id','os_major')};target['compatible']=device['compatible'][0]
 frozen=Path('/usr/lib/dmr-updater/runtime.json');meta=json.loads(frozen.read_text())
 require('frozen_runtime_integrity_before',all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==v for p,v in meta['files_sha256'].items()))
 for offset,bad in ((1,False),(2,True),(3,True)):
  print('DMR_MAINTENANCE_STAGE=copy_candidate_'+str(offset),flush=True)
  version='0.1.2-vm.'+str(offset);source=ROOT/('candidate'+str(offset))
  shutil.copytree(app,source,ignore=lambda _,names:[n for n in names if n.startswith('.') or n=='__pycache__'])
  (source/'__init__.py').write_text('__version__ = '+json.dumps(version)+'\n')
  if bad:
   server=source/'server.py';text=server.read_text();require('health_failure_injection_matches', 'if path == "/api/health":' in text)
   server.write_text(text.replace('if path == "/api/health":','if path == "/api/synthetic-unreachable-health":'))
  archive=ROOT/('candidate'+str(offset)+'.zip')
  print('DMR_MAINTENANCE_STAGE=sign_candidate_'+str(offset),flush=True)
  bundles.build_bundle(source,key,archive,version,floor+offset,core_directory=core,targets=[target])
  print('DMR_MAINTENANCE_STAGE=stage_candidate_'+str(offset),flush=True)
  stage=bundles.stage_bundle(archive)['staged_id'];unit='dmr-app-update@'+stage+'.service'
  command('systemctl','start','--no-block',unit)
  paused=False;killed=False;busy_retries=0;deadline=time.monotonic()+240
  while time.monotonic()<deadline:
   if Path('/run/lock/dmr-recording-maintenance.json').exists():
    try:
     response,_,state=api('/api/recordings/status',credentials=credentials)
     if response==401:
      credentials=record['login']();state=api('/api/recordings/status',credentials=credentials)[2]
     observed=(state.get('archive_worker',{}).get('paused') is True and state.get('ready') is True and version in (app/'__init__.py').read_text())
     paused=paused or observed
     if offset==3 and paused and state.get('ready') is True and version in (app/'__init__.py').read_text() and not killed:
      require('durable_job_before_sigkill',Path('/var/lib/dmr-updates/job.json').is_file())
      command('systemctl','kill','--kill-whom=main','--signal=KILL',unit);killed=True
    except (OSError,ValueError):pass
   state=command('systemctl','show',unit,'--property=ActiveState','--value')
   if state=='failed' and Path('/var/lib/dmr-updates/job.json').exists():
    recovery=command('systemctl','show','dmr-app-update-recover.service','--property=ActiveState','--value')
    if recovery=='failed':
     job=json.loads(Path('/var/lib/dmr-updates/job.json').read_text())
     print('DMR_MAINTENANCE_DURABLE_TASK='+json.dumps({k:job.get(k) for k in ('schema','id','stage_id','snapshot_id','transaction_id','recording')}),flush=True)
     raise RuntimeError('Actual durable recovery failed; task retained')
   if state in ('inactive','failed'):
    if state=='failed' and not Path('/var/lib/dmr-updates/job.json').exists():
     result_path=Path('/var/lib/dmr-updates/last-result.json')
     if not result_path.is_file() or json.loads(result_path.read_text()).get('staged_id')!=stage:
      code=command('systemctl','show',unit,'--property=ExecMainStatus','--value')
      if code=='75' and busy_retries<6 and not Path('/var/lib/dmr-updates/pending.json').exists():
       require('checked_busy_retry_preserves_radio_'+str(offset),radio()==original)
       require('checked_busy_retry_preserves_recordings_'+str(offset),data()==before)
       recovery=command('systemctl','show','dmr-app-update-recover.service','--property=ActiveState','--value')
       if recovery not in ('inactive','failed'):time.sleep(.5);continue
       busy_retries+=1;command('systemctl','reset-failed',unit);command('systemctl','start','--no-block',unit);continue
      diagnose();raise RuntimeError('Actual maintenance admission refused before job, status '+code)
    result_path=Path('/var/lib/dmr-updates/last-result.json')
    if result_path.is_file() and json.loads(result_path.read_text()).get('staged_id')==stage:break
   time.sleep(.2)
  else:raise TimeoutError('Real systemd update transaction')
  result=json.loads(Path('/var/lib/dmr-updates/last-result.json').read_text())
  print('DMR_MAINTENANCE_RESULT='+json.dumps(result),flush=True)
  require(('rollback' if bad else 'installation')+'_result',result.get('recovered') is True if bad else result.get('installed') is True)
  credentials=record['login']()
  wait(lambda:record['ready'](credentials,True));wait(pending)
  require('payloads_preserved_'+str(offset),data()==before)
  require('radio_instances_preserved_'+str(offset),radio()==original)
  require('pause_cleared_'+str(offset),not Path('/run/lock/dmr-recording-maintenance.json').exists())
  if bad:
   require('restored_recorder_archive_paused_during_failed_health_'+str(offset),paused)
   require('restored_successful_application_'+str(offset),api('/api/health')[2].get('application_version')=='0.1.2-vm.1')
  if offset==3:require('sigkill_recovered_by_real_onfailure_unit',killed)
 actual_start_counter()
 require('counter_test_preserves_recordings',data()==before)
 require('counter_test_preserves_radio',radio()==original)
 require('frozen_runtime_integrity_after',all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==v for p,v in meta['files_sha256'].items()))
 report={'passed':True,'checks':checks,'scope':'Real ARM64 kernel, systemd frozen entry, synthetic two-slot WAV and unmounted NFS queue; no physical Pi or RF test','physical_hotspot_changed':False}
 print('DMR_MAINTENANCE_VM_SELFTEST='+json.dumps(report),flush=True)
if __name__=='__main__':
 try:main()
 except Exception as error:
  print('DMR_MAINTENANCE_VM_SELFTEST='+json.dumps({'passed':False,'checks':checks,'error':type(error).__name__+': '+str(error)}),flush=True)
  subprocess.run(['journalctl','--no-pager','-n','75','-u','dmr-recording','-u','dmr-recording-prepare','-u','dmr-app-update*'],timeout=20)
 finally:subprocess.run(['systemctl','poweroff','--no-block'],timeout=10)
