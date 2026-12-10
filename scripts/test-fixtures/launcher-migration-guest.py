#!/usr/bin/python3 -B
"""Two real boots, exact legacy source, real CLI, and fixed-launcher recovery."""
import hashlib,http.client,json,os,platform,signal,subprocess,sys,time
from pathlib import Path
def authorized():
    return (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
            and 'dmr.launcher_test=1' in Path('/proc/cmdline').read_text()
            and set(os.listdir('/sys/class/net'))=={'lo'}
            and all(Path('/etc/'+n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-launcher-selftest-image'))
            and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
if __name__=='__main__' and not authorized():raise SystemExit('Requires an explicitly marked disposable launcher guest')
FIXTURE=Path('/usr/local/lib/dmr-launcher-fixture');WORK=Path('/var/lib/dmr-launcher-selftest');checks={}
last_error=''
admission_busy_retries=0
SYSTEM=Path('/usr/local/sbin/dmr-system-update')
LF=b'#!/bin/sh\nexec /usr/bin/python3 -B /usr/lib/dmr-updater/system-entry.py "$@"\n';CRLF=LF.replace(b'\n',b'\r\n')
def check(name,value):
    checks[name]=bool(value);print('DMR_LAUNCHER_CHECK='+json.dumps({name:bool(value)}),flush=True)
    if not value:raise RuntimeError(name)
def command(args,expected=0,timeout=180,retry_admission=False):
    global last_error,admission_busy_retries
    deadline=time.monotonic()+90
    while True:
        r=subprocess.run(args,capture_output=True,text=True,timeout=timeout);last_error=r.stderr
        (WORK/('command-'+str(len(list(WORK.glob('command-*.log'))))+'.log')).write_text(r.stdout+r.stderr)
        if (retry_admission and r.returncode==1 and 'Configuration became busy during admission probe' in r.stderr and time.monotonic()<deadline):
            admission_busy_retries+=1;print('DMR_LAUNCHER_ADMISSION_WAIT='+str(admission_busy_retries),flush=True);time.sleep(.5);continue
        if r.returncode!=expected:
            print('DMR_PRIVATE_CLI='+r.stdout[-4000:]+r.stderr[-10000:],flush=True)
            raise RuntimeError('Unexpected CLI exit '+str(r.returncode))
        return r.stdout

def health():
    c=http.client.HTTPConnection('127.0.0.1',8080,timeout=3)
    try:c.request('GET','/api/health');r=c.getresponse();return r.status==200 and json.loads(r.read(4096)).get('status')=='ready'
    finally:c.close()
def wait(fn,seconds=180):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            if fn():return
        except (OSError,ValueError,subprocess.SubprocessError,http.client.HTTPException):pass
        time.sleep(.5)
    raise RuntimeError('Guest condition timed out')
SNAPSHOT=r"""import hashlib,json,subprocess,sys
from pathlib import Path
sys.path.insert(0,'/usr/local/lib/dmr-runtime-migration')
import runtime_migrate as m;m.live_bootstrap()
from runtime_store import RuntimeStore
from runtime_lifecycle import RuntimeLifecycle,MANAGED
store=RuntimeStore('/');guard=RuntimeLifecycle(store);values,radio=guard.snapshot();state=store.state();installed=store.inspect()
physical=all(hashlib.sha256((Path('/')/name).read_bytes()).hexdigest()==digest for name,digest in installed['metadata']['files_sha256'].items())
value={'boot':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'radio':radio,'management':{u:values[u] for u in MANAGED},'accounts':guard.accounts(),'protected':{n:v for n,v in guard.fingerprints().items() if not n.startswith('var/lib/dmr-dashboard/auth.sqlite')},'version':guard.backend.version() if values[MANAGED[1]]['ActiveState']=='active' else None,'identity':installed['identity'],'physical_integrity':physical,'runtime_schema':installed['metadata'].get('recording_maintenance_schema',0),'floor':state['floor'],'job':state['job'],'state_schema':state['schema'],'management_journal':guard.load() is not None,'system_capability':b'\nRECORDING_SYSTEM_MAINTENANCE_SCHEMA = 1\n' in (store.library/'dmr_dashboard/system_updates.py').read_bytes(),'auxiliary':{}}
for unit in ('netdata.service','dmr-oled.service'):
 r=subprocess.run(['/usr/bin/systemctl','show','--property=LoadState,ActiveState,MainPID,InvocationID,NRestarts','--',unit],check=True,capture_output=True,text=True,timeout=8)
 value['auxiliary'][unit]=r.stdout
print(json.dumps(value))
"""
def snapshot():return json.loads(command(['/usr/bin/python3','-I','-B','-c',SNAPSHOT],timeout=60))
def cli(action,label=None,expected=0):
    args=['/usr/local/sbin/dmr-runtime-migrate',action]
    if label:args.append(str(FIXTURE/(label+'.zip')))
    return command(args,expected,retry_admission=True)
def retained(before,after):
    return all(before[k]==after[k] for k in ('radio','accounts','protected','version','auxiliary'))
def main():
    WORK.mkdir(exist_ok=True);fixture=json.loads((FIXTURE/'fixture.json').read_text());floor=fixture['original_floor']
    checkpoint=WORK/'checkpoint.json'
    if checkpoint.exists():
        old=json.loads(checkpoint.read_text());checks.update(old['checks'])
        wait(health);before=snapshot()
        check('actual_second_kernel_boot',before['boot']!=old['baseline']['boot'])
        check('partial_eol_journal_survives_boot',before['state_schema']==2 and before['job'] is not None and before['job'].get('system_launcher_eol') is True)
        check('known_partial_physical_state_detected',not before['physical_integrity'] and SYSTEM.read_bytes()==CRLF)
        check('launcher_staging_survives_boot',any(Path('/usr/local/sbin').glob('.dmr-launcher-*')))
        cli('recover');wait(health);restored=snapshot()
        check('boot_recovery_restores_exact_legacy_generation',restored['identity']==old['baseline']['identity'] and restored['physical_integrity'] and SYSTEM.read_bytes()==CRLF)
        check('boot_recovery_preserves_floor',restored['floor']==floor+2)
        check('boot_recovery_clears_both_journals',restored['job'] is None and not restored['management_journal'])
        check('boot_recovery_preserves_radio_and_data',retained(before,restored))
        check('accounts_config_and_version_survive_boot',all(restored[k]==old['baseline'][k] for k in ('accounts','protected','version')))
        cli('install','kill',expected=1);same=snapshot()
        check('consumed_sequence_rejected_before_management_pause',same['management']==restored['management'] and same['identity']==restored['identity'] and retained(restored,same))
        plan=json.loads(cli('plan','good'))
        check('plan_reports_eol_repair',plan['system_launcher_eol_repair'] is True)
        cli('install','good');wait(health);installed=snapshot()
        check('real_signed_eol_install_succeeds',installed['physical_integrity'] and installed['system_capability'] and SYSTEM.read_bytes()==LF and installed['floor']==floor+3)
        check('system_cli_executes_after_repair','plan' in command([str(SYSTEM),'--help']))
        check('application_cli_still_executes','install' in command(['/usr/local/sbin/dmr-app-update','--help']))
        check('install_preserves_radio_accounts_and_config',retained(restored,installed))
        cli('rollback');wait(health);rolled=snapshot()
        check('explicit_rollback_restores_exact_original_bytes',rolled['physical_integrity'] and rolled['identity']==old['baseline']['identity'] and SYSTEM.read_bytes()==CRLF)
        check('rollback_keeps_sequence_floor',rolled['floor']==floor+3 and retained(installed,rolled))
        cli('install','final');wait(health);final=snapshot()
        check('newer_signed_retry_repairs_again',final['physical_integrity'] and final['system_capability'] and SYSTEM.read_bytes()==LF and final['floor']==floor+4)
        check('final_cli_executes_and_journals_clear','plan' in command([str(SYSTEM),'--help']) and final['job'] is None and not final['management_journal'])
        check('final_radio_auxiliary_and_user_data_preserved',retained(restored,final))
        return {'passed':all(checks.values()),'checks':checks,'boots':2,'admission_busy_retries':admission_busy_retries,'scope':'Actual ARM64 kernel/systemd with exact earlier signed 13 code files, synthetic test signing key, real CLI and controlled SIGKILL; not physical Pi or sudden power loss'}
    wait(health);baseline=snapshot()
    check('legacy_code_is_coherent',baseline['physical_integrity'] and baseline['runtime_schema']==1 and not baseline['system_capability'] and SYSTEM.read_bytes()==CRLF)
    try:subprocess.run([str(SYSTEM),'--help'],capture_output=True,timeout=10)
    except FileNotFoundError:check('legacy_crlf_exec_failure_reproduced',True)
    else:check('legacy_crlf_exec_failure_reproduced',False)
    cli('install','kill',expected=1)
    check('old_exact_byte_refusal_reproduced','Outside updater launchers must remain byte-identical' in last_error)
    after=snapshot()
    # CLI errors are in command logs; exact old outside policy must leave the generation intact.
    check('old_cli_refuses_without_committing',after['identity']==baseline['identity'] and after['floor']==floor and after['job'] is None and not after['management_journal'])
    check('old_refusal_preserves_radio_and_user_data',retained(baseline,after))
    upgrade=json.loads(command(['/usr/bin/python3','-I','-B',str(FIXTURE/'tools-upgrade.py')]))
    upgraded=snapshot()
    check('tool_cohort_atomically_upgraded',upgrade['atomic_cohort_verified'] and upgrade['management_and_radio_instances_preserved'])
    check('tool_upgrade_preserves_live_instances',upgraded['management']==after['management'] and retained(after,upgraded))
    check('new_plan_explicitly_reports_eol_repair',json.loads(cli('plan','kill'))['system_launcher_eol_repair'] is True)
    cli('install','bad',expected=1);bad=snapshot()
    check('candidate_health_failure_restores_legacy_cli_and_metadata',bad['physical_integrity'] and bad['identity']==baseline['identity'] and SYSTEM.read_bytes()==CRLF)
    check('failed_candidate_consumes_floor_without_data_loss',bad['floor']==floor+1 and retained(upgraded,bad))
    r=subprocess.run(['/usr/bin/python3','-I','-B',str(FIXTURE/'worker.py')],capture_output=True,text=True,timeout=180)
    (WORK/'kill-worker.log').write_text(r.stdout+r.stderr)
    check('actual_sigkill_after_launcher_file_fsync',r.returncode==-signal.SIGKILL)
    pending=snapshot()
    check('mixed_state_is_explicitly_journaled',pending['state_schema']==2 and pending['job'] is not None and pending['job'].get('system_launcher_eol') is True and not pending['physical_integrity'] and pending['floor']==floor+2)
    check('kill_preserves_radio_and_account_data',all(pending[k]==baseline[k] for k in ('radio','accounts','protected','auxiliary')))
    checkpoint.write_text(json.dumps({'checks':checks,'baseline':baseline})+'\n')
    with checkpoint.open('rb') as f:os.fsync(f.fileno())
    print('DMR_LAUNCHER_CHECKPOINT='+json.dumps({'passed':True,'awaiting_second_boot':True,'checks':checks}),flush=True)
    return None
if __name__=='__main__':
    try:
        result=main()
        if result is not None:
            (WORK/'result.json').write_text(json.dumps(result)+'\n');print('DMR_LAUNCHER_RESULT='+json.dumps(result),flush=True)
    except Exception as error:
        import traceback
        traceback.print_exc();print('DMR_LAUNCHER_RESULT='+json.dumps({'passed':False,'checks':checks,'error_type':type(error).__name__}),flush=True)
        subprocess.run(['/usr/bin/systemctl','status','dmr-dashboard','dmr-control','--no-pager'],check=False)
    subprocess.run(['/usr/bin/systemctl','poweroff'],check=False)
