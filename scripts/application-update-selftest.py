#!/usr/bin/python3
"""Real systemd app-update integration, disposable networkless VM ONLY."""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

checks={};details={}
def require(name,value):
    checks[name]=bool(value)
    if not value:raise RuntimeError(name)
def run(args,timeout=30):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=timeout)
def wait(fn,seconds=240):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        try:
            value=fn()
            if value:return value
        except (OSError,ValueError,http.client.HTTPException):pass
        time.sleep(1)
    raise RuntimeError('condition_timeout')
def api(path,data=None,credentials=None):
    connection=http.client.HTTPConnection('127.0.0.1',8080,timeout=10)
    headers={'Origin':'http://127.0.0.1:8080','Content-Type':'application/json'}
    if credentials:headers.update(credentials)
    try:
        connection.request('POST' if data is not None else 'GET',path,json.dumps(data) if data is not None else None,headers)
        response=connection.getresponse();body=response.read(65537)
        if len(body)>65536:raise ValueError('response_limit')
        return response.status,dict(response.getheaders()),json.loads(body)
    finally:connection.close()
def login(account):
    status,headers,body=api('/api/login',account)
    if status!=200:raise RuntimeError('test_account_login')
    return {'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':body['csrf']}
def health(version):
    status,headers,body=api('/api/health')
    return status==200 and body.get('application_version')==version
def users():
    with closing(sqlite3.connect('file:/var/lib/dmr-dashboard/auth.sqlite?mode=ro',uri=True)) as db:
        return db.execute('SELECT name,salt,password FROM users ORDER BY name').fetchall()
def settings():
    return {p.name:hashlib.sha256(p.read_bytes()).digest() for p in Path('/etc/mmdvm-dmr').iterdir() if p.is_file() and not p.is_symlink()}
def unit_done(unit,stage):
    output=run(['systemctl','show',unit,'--property=ActiveState,Result,Job']).stdout
    values=dict(line.split('=',1) for line in output.splitlines() if '=' in line)
    result=Path('/var/lib/dmr-updates/last-result.json')
    if values.get('ActiveState')=='failed' and not Path('/var/lib/dmr-updates/job.json').exists() and (not result.exists() or json.loads(result.read_text()).get('staged_id')!=stage):
        raise RuntimeError('update_unit_failed_before_result')
    if values.get('ActiveState') not in ('inactive','failed') or (values.get('Job') or '0').split(' ',1)[0]!='0' or Path('/var/lib/dmr-updates/job.json').exists() or not result.exists():return None
    record=json.loads(result.read_text())
    return (values,record) if record.get('staged_id')==stage else None

def verify_factory_trust(root=Path('/')):
    from dmr_dashboard import update_bundle as bundle
    from dmr_dashboard.update_admin import runtime_ready
    require('factory_update_runtime_valid',runtime_ready(root))
    metadata=bundle._json(bundle._read_regular(root/'usr/lib/dmr-updater/runtime.json',16384,trusted=True))
    identity=metadata.get('release_trust',{'configured':False})
    trust=root/'etc/dmr-updates'
    if identity.get('configured') is True:
        key,key_id,floor=bundle._load_trust(root)
        require('factory_release_identity_matches',key_id==identity.get('key_id') and floor==identity.get('minimum_sequence'))
        expected=identity.get('files_sha256',{})
        require('factory_release_public_files_match',set(expected)=={'release-ed25519.der','bootstrap.json','channel.json'} and all(hashlib.sha256(bundle._read_regular(trust/name,16384,trusted=True)).hexdigest()==digest for name,digest in expected.items()))
        return {'configured':True,'key_id':key_id,'minimum_sequence':floor,'test_replacement_planned':True}
    require('no_unexpected_signing_bootstrap',not any((trust/name).exists() for name in ('release-ed25519.der','bootstrap.json','channel.json')))
    return {'configured':False,'test_replacement_planned':True}


def main():
    require('disposable_image_guard',Path('/etc/dmr-ui-selftest-image').is_file() and os.geteuid()==0 and Path('/etc/dmr-headless-image').is_file())
    require('no_external_network',not Path('/sys/class/net/eth0').exists())
    account=json.loads(sys.stdin.read(4096))
    require('synthetic_account_only',account.get('username')=='ui_selftest' and isinstance(account.get('password'),str))
    sys.path.insert(0,'/opt/dmr-dashboard')
    from dmr_dashboard import __version__ as baseline
    from dmr_dashboard import update_bundle as bundle
    profile_path=Path('/opt/dmr-dashboard/dmr_dashboard/software.json')
    software_profile=json.loads(profile_path.read_text()) if profile_path.is_file() else None
    if software_profile:
        original_record=json.loads(Path('/usr/lib/dmr-updater/factory-application.json').read_text())
        require('factory_application_bytes_before_test_fixtures',all(hashlib.sha256((Path('/opt/dmr-dashboard')/name).read_bytes()).hexdigest()==entry['sha256'] for name,entry in original_record['files'].items()))
        # QEMU emulates Pi4 hardware. Simulate only the userspace identity read
        # for software update testing; never alter production DTBs or code.
        from dmr_dashboard.device_profile import inventory,compatible
        if not compatible(software_profile,inventory()):
            source=Path('/run/dmr-selftest-compatible');source.write_bytes(software_profile['targets'][0]['compatible'].encode()+b'\0')
            target=Path('/sys/firmware/devicetree/base/compatible')
            require('vm_device_property_exists',target.is_file())
            details['virtual_identity_original_compatible']=target.read_bytes().decode(errors='replace').split('\0')
            run(['mount','--bind',str(source),str(target)])
            require('guarded_vm_identity_fixture_applied',compatible(software_profile,inventory()))
            details['hardware_identity_simulated_for_software_update_only']=True
    # No RF device is attached to the VM. Keep native services stopped and
    # verify this policy survives the application operations below.
    run(['systemctl','stop','mmdvm-dmr-host.service','mmdvm-dmr-gateway.service'])
    run(['systemctl','stop','dmr-ids-update.timer','dmr-ids-update.service','dmr-ids-refresh.service'])
    run(['systemctl','reset-failed','dmr-ids-update.service','dmr-ids-refresh.service'])
    timer=Path('/run/systemd/system/dmr-ids-update.timer.d/update-test.conf');timer.parent.mkdir(parents=True,exist_ok=True)
    timer.write_text('[Timer]\nOnBootSec=\nOnUnitActiveSec=\nOnActiveSec=24h\nRandomizedDelaySec=0\n')
    run(['systemctl','daemon-reload']);run(['systemctl','start','dmr-ids-update.timer'])
    good=baseline+'-vm-good';bad=baseline+'-vm-bad';interrupted=baseline+'-vm-interrupted'
    original_users=users();original_settings=settings();old_session=login(account)
    trust=Path('/etc/dmr-updates');trust.mkdir(mode=0o700,exist_ok=True)
    # Factory authority is validated first; only this guarded disposable VM
    # then replaces public trust with temporary test material for failure cases.
    details['factory_release_trust']=verify_factory_trust()
    with tempfile.TemporaryDirectory(prefix='dmr-update-vm-') as directory:
        work=Path(directory);key=work/'test.pem';public=work/'test.der'
        run(['/usr/bin/openssl','genpkey','-algorithm','ED25519','-out',str(key)]);key.chmod(0o600)
        run(['/usr/bin/openssl','pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public)])
        (trust/'release-ed25519.der').write_bytes(public.read_bytes())
        (trust/'bootstrap.json').write_text(json.dumps({'schema':1,'product':bundle.PRODUCT,'key_id':hashlib.sha256(public.read_bytes()).hexdigest(),'minimum_sequence':0}))
        core_input=None
        if software_profile and software_profile['components']:
            core_input=work/'native-input';core_input.mkdir();projects={}
            for name,entry in software_profile['components'].items():
                shutil.copyfile(Path('/opt/dmr-dashboard/dmr_dashboard/native')/name,core_input/name)
                projects[name]={'binary':name,**entry}
            (core_input/'build-result.json').write_text(json.dumps({'projects':projects}))
        def stage(version,sequence,broken=False):
            source=work/('release-'+str(sequence))/'dmr_dashboard'
            shutil.copytree('/opt/dmr-dashboard/dmr_dashboard',source,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.dmr-update-id'))
            (source/'__init__.py').write_text('__version__ = "'+version+'"\n')
            if broken:(source/'server.py').write_text('raise RuntimeError("SYNTHETIC_UPDATE_HEALTH_FAILURE")\n')
            package=work/('release-'+str(sequence)+'.zip')
            bundle.build_bundle(source,key,package,version,sequence,core_directory=core_input,targets=software_profile['targets'] if software_profile else None)
            return bundle.stage_bundle(package)['staged_id']
        def channel_probe(identifier,current=False):
            if not Path('/etc/dmr-channel-selftest-image').is_file():return identifier
            command=['/usr/bin/python3','-B','/usr/local/lib/dmr-application-channel-selftest.py',identifier]
            if current:command.append('--current')
            if Path('/etc/dmr-index-selftest-image').is_file():command.extend(['--index-signing-key',str(key)])
            probe=subprocess.run(command,input=json.dumps(account),capture_output=True,text=True,timeout=2400)
            lines=[line[len('DMR_CHANNEL_SELFTEST='):] for line in probe.stdout.splitlines() if line.startswith('DMR_CHANNEL_SELFTEST=')]
            if not lines:raise RuntimeError('channel_result_missing')
            result=json.loads(lines[-1]);prefix='channel_current_' if current else 'channel_initial_'
            checks.update({prefix+name:value for name,value in result['checks'].items()})
            details[prefix+'integration']=result['details']
            require(prefix+'completed',probe.returncode==0 and result['passed'])
            return result['staged_id'] if not current else identifier
        staged=channel_probe(stage(good,1))
        code,headers,status=api('/api/updates',credentials=old_session)
        details['initial_readiness']={'http_status':code,**{name:status.get(name) for name in ('runtime_ready','trust_ready','service_ready','can_install','state','phase')}}
        require('authenticated_status_ready',code==200 and status.get('can_install') is True and any(r['staged_id']==staged for r in status['staged']))
        require('boot_recovery_service_completed',run(['systemctl','is-active','dmr-app-recover.service']).stdout.strip()=='active')
        code,headers,response=api('/api/updates/install',{'staged_id':staged,'confirm_radio':True},old_session)
        require('real_http_job_submission',code==200 and response.get('accepted') is True)
        values,result=wait(lambda:unit_done('dmr-app-update@'+staged+'.service',staged),600)
        require('real_service_install_committed',values.get('Result')=='success' and result.get('installed') is True)
        require('new_application_health',bool(wait(lambda:health(good))))
        require('restart_invalidates_old_session',api('/api/updates',credentials=old_session)[0]==401)
        session=login(account)
        require('existing_account_relogin',api('/api/updates',credentials=session)[0]==200 and users()==original_users)
        require('configuration_preserved_after_install',settings()==original_settings)
        require('sequence_committed',json.loads(Path('/var/lib/dmr-updates/state.json').read_text())['highest_sequence']==1)
        channel_probe(staged,current=True)
        failed=stage(bad,2,broken=True)
        code,headers,response=api('/api/updates/install',{'staged_id':failed,'confirm_radio':True},session)
        require('unhealthy_release_submitted',code==200 and response.get('accepted') is True)
        values,result=wait(lambda:unit_done('dmr-app-update@'+failed+'.service',failed),600)
        require('unhealthy_release_restored_previous',values.get('Result')!='success' and result.get('recovered') is True and not result.get('kept_committed_program'))
        require('previous_application_healthy_after_failure',bool(wait(lambda:health(good))))
        require('failure_keeps_sequence',json.loads(Path('/var/lib/dmr-updates/state.json').read_text())['highest_sequence']==1)
        require('failure_preserves_account_and_settings',users()==original_users and settings()==original_settings)
        interrupted_stage=stage(interrupted,3)
        # Stop a separate genuine worker process exactly after its durable
        # activation, without Python cleanup. This is not a physical power cut.
        child="import os,sys;sys.path.insert(0,'/usr/lib/dmr-updater')\nfrom dmr_dashboard.update_worker import UpdateWorker\nw=UpdateWorker()\nactivate=w.tx.activate\ndef abort(identifier):\n activate(identifier)\n os._exit(73)\nw.tx.activate=abort\nw.install("+repr(interrupted_stage)+")\n"
        loss=subprocess.run(['/usr/bin/python3','-I','-B','-c',child],capture_output=True,text=True,timeout=180)
        require('abrupt_process_loss_checkpoint',loss.returncode==73 and Path('/var/lib/dmr-updates/job.json').exists() and Path('/var/lib/dmr-updates/pending.json').exists())
        run(['systemctl','start','dmr-app-update-recover.service'],timeout=240)
        require('real_recovery_service_restores_previous',bool(wait(lambda:health(good))) and not Path('/var/lib/dmr-updates/job.json').exists() and not Path('/var/lib/dmr-updates/pending.json').exists())
        require('recovery_keeps_sequence',json.loads(Path('/var/lib/dmr-updates/state.json').read_text())['highest_sequence']==1)
        require('recovery_preserves_account_and_settings',users()==original_users and settings()==original_settings)
        require('timer_restored_active',run(['systemctl','is-active','dmr-ids-update.timer']).stdout.strip()=='active')
        states=run(['systemctl','show','mmdvm-dmr-host.service','mmdvm-dmr-gateway.service','--property=ActiveState','--value']).stdout.split()
        require('native_services_remain_stopped',states==['inactive','inactive'])
        session=login(account);code,headers,status=api('/api/updates',credentials=session)
        require('final_authenticated_recovery_status',code==200 and status.get('last_result',{}).get('recovered') is True)
        if Path('/etc/dmr-reboot-selftest-image').is_file():
            from dmr_dashboard.app_transaction import _atomic_json
            reboot_root=Path('/var/lib/dmr-update-reboot-selftest');reboot_root.mkdir(mode=0o700)
            boot_stage=stage(baseline+'-vm-boot-interrupted',4)
            expected={'schema':1,'version':good,'sequence':1,'staged_id':boot_stage,
                      'users_sha256':hashlib.sha256(json.dumps(users()).encode()).hexdigest(),
                      'settings_sha256':{name:digest.hex() for name,digest in settings().items()}}
            _atomic_json(reboot_root/'expected.json',expected)
            boot_child=child.replace(interrupted_stage,boot_stage)
            loss=subprocess.run(['/usr/bin/python3','-I','-B','-c',boot_child],capture_output=True,text=True,timeout=180)
            require('reboot_checkpoint_worker_exit',loss.returncode==73)
            require('reboot_checkpoint_journals_pending',Path('/var/lib/dmr-updates/job.json').is_file() and Path('/var/lib/dmr-updates/pending.json').is_file())
            os.sync()

    details.update(real_systemd=True,real_http=True,test_signing_keys_only=True,physical_power_cut=False,native_services_deliberately_stopped=True)

if __name__=='__main__':
    try:main()
    except Exception as error:
        checks['completed_without_exception']=False
        details['error']=type(error).__name__+': '+str(error)
    record={'checks':checks,'details':details,'passed':bool(checks) and all(checks.values())}
    print('DMR_UPDATE_SELFTEST='+json.dumps(record),flush=True)
    raise SystemExit(0 if record['passed'] else 1)
