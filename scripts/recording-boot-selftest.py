#!/usr/bin/python3
"""Actual systemd and reboot acceptance; marked NIC-less synthetic VM only."""
import hashlib,http.client,io,json,os,pwd,runpy,socket,struct,subprocess,sys,time,wave
from pathlib import Path
sys.path.insert(0,'/opt/dmr-dashboard')
helpers=runpy.run_path('/usr/local/lib/dmr-power-boot-helpers.py',run_name='helpers')
api=helpers['api'];wait=helpers['wait'];health=helpers['health']
ROOT=Path('/var/lib/dmr-recording-selftest');checks={}
def require(name,value):
    checks[name]=bool(value)
    if not value:raise RuntimeError(name)
def command(*args):return subprocess.check_output(args,text=True).strip()
def cores():
    return {unit:command('systemctl','show',unit,'--property=MainPID','--value')
            for unit in ('mmdvm-dmr-host','mmdvm-dmr-gateway','dmr-dashboard')}
def ready(credentials,enabled=None):
    status,_,body=api('/api/recording/settings',credentials=credentials)
    return status==200 and body.get('ready') is True and (enabled is None or body['configuration']['enabled'] is enabled)
def login():
    status,headers,body=api('/api/login',{'username':'synthetic_recorder','password':'SYNTHETIC-VM-recording-password'})
    require('administrator_login',status==200)
    return {'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':body['csrf']}
def audio(identifier,credentials):
    c=http.client.HTTPConnection('127.0.0.1',8080,timeout=30)
    try:
        c.request('GET','/api/recordings/'+identifier+'/audio.wav',headers=credentials)
        r=c.getresponse();data=r.read(50000)
        require('authenticated_wav_response',r.status==200)
        with wave.open(io.BytesIO(data)) as w:
            print('DMR_RECORDING_VM_WAV_HEADER='+json.dumps({'channels':w.getnchannels(),'width':w.getsampwidth(),'rate':w.getframerate(),'frames':w.getnframes()}),flush=True)
            require('wav_pcm_8k_mono_2point4_seconds',(w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes())==(1,2,8000,19200))
            require('wav_non_silent',w.readframes(19200)!=bytes(38400))
        return hashlib.sha256(data).hexdigest()
    finally:c.close()
def send_synthetic():
    # Raw IP uses only 127.0.0.1 inside this VM; never take core UDP sockets.
    signals=json.loads(Path('/usr/local/lib/dmr-recording-test-data/recording-signals.json').read_text())['cases']
    frames=Path('/usr/local/lib/dmr-recording-test-data/synthetic-voice.ambe').read_bytes()
    require('synthetic_vectors_only',len(frames)==1080)
    emission={'packets':0,'maximum_send_gap_seconds':0.,'previous':None}
    with socket.socket(socket.AF_INET,socket.SOCK_RAW,socket.IPPROTO_RAW) as sock:
        def send(slot,n,kind,voice=None):
            flags=(128 if slot==2 else 0)|{'header':33,'end':34,'voice':1}[kind]
            burst=voice if voice is not None else bytes.fromhex(signals['group' if kind=='header' else 'end'])
            data=b'DMRD'+bytes([n])+(1000001).to_bytes(3,'big')+(9).to_bytes(3,'big')+bytes(4)+bytes([flags])+slot.to_bytes(4,'big')+burst+bytes(2)
            ports=(62032,62031) if slot==1 else (62031,62032)
            udp=struct.pack('!HHHH',*ports,8+len(data),0)+data
            ip=struct.pack('!BBHHHBBH4s4s',0x45,0,20+len(udp),0,0,64,17,0,socket.inet_aton('127.0.0.1'),socket.inet_aton('127.0.0.1'))
            now=time.monotonic()
            if emission['previous'] is not None:
                emission['maximum_send_gap_seconds']=max(emission['maximum_send_gap_seconds'],now-emission['previous'])
            emission['previous']=now
            sock.sendto(ip+udp,('127.0.0.1',ports[1]))
            emission['packets']+=1
        for slot in (1,2):send(slot,0,'header')
        time.sleep(.1)
        for n in range(40):
            bits=''.join(format(x,'08b') for x in frames[n*27:n*27+27])
            voice=bytearray(int(bits[:108]+'0'*48+bits[108:],2).to_bytes(33,'big'))
            emb=bytes.fromhex(signals['emb']['16'])
            for index,mask in ((13,15),(14,240),(18,15),(19,240)):
                voice[index]=(voice[index]&~mask)|(emb[index]&mask)
            for slot in (1,2):send(slot,n+1,'voice',voice)
            time.sleep(.06)
        for slot in (1,2):send(slot,41,'end')
    emission.pop('previous')
    print('DMR_RECORDING_VM_EMITTER='+json.dumps(emission),flush=True)
def main():
    require('marked_disposable_vm_only',os.geteuid()==0 and all(Path('/etc/'+x).is_file() for x in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-recording-selftest-image')))
    require('no_physical_uart_or_external_network','Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text() and set(os.listdir('/sys/class/net'))=={'lo'})
    wait(health);ROOT.mkdir(mode=0o700,exist_ok=True)
    checkpoint=ROOT/'checkpoint.json'
    if checkpoint.exists():
        prior=json.loads(checkpoint.read_text())
        require('actual_boot_id_changed',Path('/proc/sys/kernel/random/boot_id').read_text().strip()!=prior['boot_id'])
        last_recovery=None
        def recovered():
            nonlocal last_recovery
            status,_,body=api('/api/power/recovery',{'receipt':prior['receipt']})
            observed=json.dumps({'status':status,'body':body},sort_keys=True)
            if observed!=last_recovery:
                print('DMR_RECORDING_VM_RECOVERY='+observed,flush=True);last_recovery=observed
            return status==200 and body.get('phase')=='recovered' and body.get('boot_changed') and body.get('services_restored')
        require('real_reboot_recovery_including_recorder',wait(recovered))
        credentials=login()
        require('enabled_recorder_ready_after_reboot',wait(lambda:ready(credentials,True)))
        rows=api('/api/recordings',credentials=credentials)[2]['items']
        require('two_ptt_index_entries_survive',len(rows)==2 and {x['id'] for x in rows}==set(prior['audio_sha256']))
        for row in rows:require('wav_bytes_survive_'+str(row['slot']),audio(row['id'],credentials)==prior['audio_sha256'][row['id']])
        require('configuration_survives',helpers['config_hash']()==prior['configuration_sha256'])
        for unit in ('dmr-dashboard','dmr-control','mmdvm-dmr-host','mmdvm-dmr-gateway','netdata','dmr-recording'):
            require(unit+'_active_after_reboot',command('systemctl','is-active',unit)=='active')
        require('controller_did_not_restart_after_client_disconnects',command('systemctl','show','dmr-control','--property=NRestarts','--value')=='0')
        checks.update(prior['checks'])
        report={'passed':all(checks.values()),'checks':checks,'scope':'Real ARM64 kernel/systemd, synthetic source overlay, NullController, NIC-less; not Pi 5 RF or intelligible handset speech','nfs_queue_reboot_test':False}
        (ROOT/'result.json').write_text(json.dumps(report))
        print('DMR_RECORDING_VM_SELFTEST='+json.dumps(report),flush=True)
        subprocess.run(['systemctl','poweroff','--no-block'],check=True);return
    require('bootstrap_synthetic_admin',api('/api/bootstrap',{'username':'synthetic_recorder','password':'SYNTHETIC-VM-recording-password'})[0]==200)
    credentials=login();original=cores()
    require('real_installer_runs',subprocess.run([sys.executable,'-B','/usr/local/lib/dmr-install-recording-component.py']).returncode==0)
    require('default_off_daemon_ready',wait(lambda:ready(credentials,False)))
    require('installation_preserves_core_instances',cores()==original)
    require('anonymous_recordings_denied',api('/api/recordings')[0]==401)
    require('csrf_required',api('/api/recording/settings',{'enabled':True},{'Cookie':credentials['Cookie']})[0]==403)
    require('empty_authorization_rejected',api('/api/recording/settings',{'enabled':True},credentials)[0]==400)
    config={'enabled':True,'retention_days':0,'channels':[{'slot':1,'target':9,'private':False,'direction':'RF'},{'slot':2,'target':9,'private':False,'direction':'NET'}]}
    status,_,body=api('/api/recording/settings',config,credentials)
    require('real_admin_configuration_accepted',status==200 and body.get('ok') is True)
    require('capture_enabled_and_ready',wait(lambda:ready(credentials,True)))
    pid=command('systemctl','show','dmr-recording','--property=MainPID','--value')
    values=dict(line.split(':',1) for line in Path('/proc/'+pid+'/status').read_text().splitlines() if ':' in line)
    require('dedicated_nonroot_uid',int(values['Uid'].split()[0])==pwd.getpwnam('dmr-recorder').pw_uid!=0)
    require('effective_capability_only_net_raw',int(values['CapEff'].strip(),16)==1<<13)
    require('not_in_privileged_web_group',pwd.getpwnam('dmr-dashboard').pw_gid not in map(int,values['Groups'].split()))
    send_synthetic()
    def completed():
        status,_,body=api('/api/recordings',credentials=credentials)
        return body['items'] if status==200 and len(body.get('items',[]))==2 else None
    rows=wait(completed)
    require('slot_direction_not_mixed_or_duplicated',{(x['slot'],x['direction']) for x in rows}=={(1,'RF'),(2,'NET')})
    status,_,stats=api('/api/recordings/status',credentials=credentials)
    print('DMR_RECORDING_VM_CAPTURE_STATS='+json.dumps({key:stats.get(key) for key in ('ready','active_writers','queued_frames','busy_io','application_queue_drops','kernel_packet_statistics','warning')}),flush=True)
    print('DMR_RECORDING_VM_SEGMENTS='+json.dumps([{key:row.get(key) for key in ('slot','direction','audio_seconds','ended_reason','missing_packets')} for row in rows]),flush=True)
    hashes={row['id']:audio(row['id'],credentials) for row in rows}
    require('real_kernel_packet_statistics_available',status==200 and isinstance(stats.get('kernel_packet_statistics'),dict))
    require('recording_path_no_queue_or_kernel_drops',stats['application_queue_drops']==0 and stats['kernel_packet_statistics']['dropped_packets']==0)
    require('recording_preserves_core_instances',cores()==original)
    subprocess.run(['systemctl','stop','dmr-recording'],check=True)
    require('recorder_offline_web_and_radio_healthy',health() and cores()==original and api('/api/recordings',credentials=credentials)[0]==503)
    subprocess.run(['systemctl','start','dmr-recording'],check=True)
    require('recorder_returns_with_index',wait(lambda:ready(credentials,True)) and len(api('/api/recordings',credentials=credentials)[2]['items'])==2)
    require('real_guard_admits_idle',wait(lambda:api('/api/power',credentials=credentials)[2].get('can_prepare')))
    deadline=time.monotonic()+180
    while True:
        status,_,prepared=api('/api/power/prepare',{},credentials)
        if status==200 and prepared.get('confirmation'):break
        # A readiness snapshot is not an idle lease. Retry only a definite
        # rejection that explicitly asks us to wait, never an unknown response.
        message=str(prepared.get('error',''))
        print('DMR_RECORDING_VM_PREPARE_RESPONSE='+json.dumps({'status':status,'body':prepared}),flush=True)
        if status!=400 or not any(word in message for word in ('等待','忙','空闲','稍后','未确认')) or time.monotonic()>=deadline:
            raise RuntimeError('prepare rejected: '+str(status)+' '+json.dumps(prepared))
        time.sleep(2)
    require('prepare_confirmation_before_reboot',True)
    checkpoint.write_text(json.dumps({'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'receipt':prepared['receipt'],'configuration_sha256':helpers['config_hash'](),'audio_sha256':hashes,'checks':checks}))
    checkpoint.chmod(0o600)
    with checkpoint.open('rb') as f:os.fsync(f.fileno())
    status,_,accepted=api('/api/power/reboot',{'confirmation':prepared['confirmation']},credentials)
    require('confirmed_guest_reboot_accepted',status==200 and accepted.get('accepted') is True)
    print('DMR_RECORDING_VM_STAGE=confirmed_guest_reboot_requested',flush=True)
    time.sleep(180)
    raise RuntimeError('Guest reboot did not terminate first boot')
if __name__=='__main__':
    try:main()
    except Exception as error:
        print('DMR_RECORDING_VM_SELFTEST='+json.dumps({'passed':False,'checks':checks,'error':type(error).__name__+': '+str(error)}),flush=True)
        try:
            result=subprocess.run(['systemctl','show','dmr-dashboard','dmr-control','mmdvm-dmr-host','mmdvm-dmr-gateway','netdata','dmr-recording','--property=Id,ActiveState,SubState,NRestarts'],
                                  capture_output=True,text=True,timeout=8)
            print('DMR_RECORDING_VM_UNITS='+result.stdout[:8192],flush=True)
            from dmr_dashboard.recording_rpc import request
            live=request('status')
            print('DMR_RECORDING_VM_FINAL_CAPTURE='+json.dumps({key:live.get(key) for key in ('ready','capture_ready','queued_frames','active_writers','warning')}),flush=True)
        except Exception as diagnostic:
            print('DMR_RECORDING_VM_DIAGNOSTIC_ERROR='+type(diagnostic).__name__+': '+str(diagnostic),flush=True)
        try:subprocess.run(['journalctl','--no-pager','-n','80','-u','dmr-recording','-u','dmr-recording-prepare','-u','dmr-control'],timeout=10)
        except (OSError,subprocess.SubprocessError) as diagnostic:
            print('DMR_RECORDING_VM_JOURNAL_ERROR='+type(diagnostic).__name__,flush=True)
        finally:subprocess.run(['systemctl','poweroff','--no-block'],timeout=8)
        raise SystemExit(1)
