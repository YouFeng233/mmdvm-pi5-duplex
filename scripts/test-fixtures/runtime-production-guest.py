#!/usr/bin/python3 -B
"""Installed production command in a uniquely marked NIC-less NullController VM."""
import json,os,platform,runpy,subprocess,sys,time
from pathlib import Path

def authorized():
    return (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
            and all(v in Path('/proc/cmdline').read_text() for v in ('dmr.runtime_production_test=1','dmr.runtime_migration_test=1'))
            and set(os.listdir('/sys/class/net'))=={'lo'}
            and all(Path('/etc/'+v).is_file() for v in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-runtime-migration-selftest-image','dmr-runtime-production-selftest-image'))
            and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
if __name__=='__main__' and not authorized():raise SystemExit('Requires an explicitly marked disposable runtime production guest')
# The fixed production tools intentionally reject cache/extra entries.
sys.dont_write_bytecode=True
sys.path.insert(0,'/usr/local/lib/dmr-runtime-migration')
checks={};work=Path('/run/dmr-runtime-production-test');fixture={}
def check(name,value):
    checks[name]=bool(value);print('DMR_PRODUCTION_CHECK='+json.dumps({name:bool(value)}),flush=True)
    if not value:raise RuntimeError(name)
def main():
    from runtime_bundle import build
    from runtime_device import probe
    from runtime_store import RuntimeStore
    from runtime_lifecycle import RuntimeLifecycle,SystemdManagement,MANAGED,RADIO,POWER_UNIT
    fixture.update(runpy.run_path('/usr/local/lib/dmr-runtime-fixture/full-migration-guest.py',run_name='runtime_helpers'))
    work.mkdir(mode=0o700);store=RuntimeStore('/');backend=SystemdManagement();guard=RuntimeLifecycle(store,backend=backend)
    fixture['wait'](lambda:backend.version());fixture['wait'](lambda:guard.snapshot())
    profile=probe();print('DMR_PRODUCTION_DEVICE='+json.dumps(profile),flush=True)
    check('actual_64_bit_userspace_and_os_observed',profile['architecture']=='arm64' and profile['os_id']=='debian' and profile['os_major']=='13')
    check('package_target_uses_actual_emulated_dt_not_assumed_pi5',profile['compatible'][0]!='raspberrypi,5-model-b')
    fixture['prepare_account']();users=fixture['account_hash']();baseline=store.inspect()['identity'];initial=store.state()['floor']
    voice={u:{k:backend.state(u)[k] for k in ('MainPID','InvocationID','NRestarts')} for u in RADIO}
    def management():return {u:{k:backend.state(u)[k] for k in ('MainPID','InvocationID','NRestarts')} for u in MANAGED}
    original_management=management()
    def core_unchanged():return {u:{k:backend.state(u)[k] for k in ('MainPID','InvocationID','NRestarts')} for u in RADIO}==voice
    targets=[{'compatible':profile['compatible'][0],'architecture':'arm64','os_id':'debian','os_major':'13'}]
    package=work/'valid.zip';base=Path('/usr/local/lib/dmr-runtime-fixture')
    build(base/'new-factory',base/'key.pem',package,'0.1.2-dev.10',initial+1,targets)
    wrong=work/'wrong-board.zip';build(base/'new-factory',base/'key.pem',wrong,'0.1.2-dev.10',initial+1,[{**targets[0],'compatible':'invalid,wrong-board'}])
    bad=work/'invalid.zip';bad.write_bytes(b'invalid-synthetic-package')
    def cli(action,path=None,expected=0,reason=None):
        args=['/usr/local/sbin/dmr-runtime-migrate',action]+([str(path)] if path is not None else [])
        result=subprocess.run(args,capture_output=True,text=True,timeout=180)
        (work/(action+'-'+str(len(checks))+'.log')).write_text(result.stdout+result.stderr)
        if result.returncode!=expected:print('DMR_PRIVATE_CLI_FAILURE='+result.stdout[-4000:]+result.stderr[-8000:],flush=True)
        check(action+'_expected_exit_'+str(len(checks)),result.returncode==expected)
        if expected:
            try:failure=json.loads(result.stderr)
            except ValueError:failure={}
            valid=(isinstance(failure,dict) and failure.get('ok') is False and isinstance(failure.get('error'),str) and isinstance(reason,str) and bool(reason) and reason in failure['error'])
            if not valid:print('DMR_PRIVATE_WRONG_REJECTION='+result.stderr[-8000:],flush=True)
            check(action+'_specific_rejection_'+str(len(checks)),valid)
            return None
        return json.loads(result.stdout)
    from runtime_migrate import TOOL_FILES
    check('clean_fixed_tools_and_bytecode_disabled',sys.dont_write_bytecode and {p.name for p in Path('/usr/local/lib/dmr-runtime-migration').iterdir()}==TOOL_FILES)
    result=cli('plan',package)
    check('valid_entry_proven_before_negative_cases',result['planned'] and not result['installed'] and store.state()['floor']==initial)
    for path,reason in ((wrong,'does not match board'),(bad,'Invalid runtime archive')):
        cli('plan',path,1,reason);cli('install',path,1,reason)
    check('invalid_inputs_do_not_pause_management',management()==original_management)
    check('invalid_inputs_leave_floor_binding_and_journals_untouched',store.state()['floor']==initial and not (store.state_dir/'device.json').exists() and not guard.journal.exists() and store.state()['job'] is None)
    power=Path('/var/lib/dmr-updates/power-request.json');previous=power.read_bytes() if power.exists() else None
    def receipt(phase,expiry):
        value={'schema':1,'id':'a'*32,'phase':phase,'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'created':1,'expires_uptime':expiry,'confirmation_digest':'b'*64,'receipt_digest':'c'*64,'expected_services':list((*MANAGED,*RADIO))}
        power.write_text(json.dumps(value));power.chmod(0o600);return power.read_bytes()
    try:
        for phase,expiry in (('prepared',time.monotonic()+100),('queued',0),('rebooting',0)):
            raw=receipt(phase,expiry);cli('plan',package,1,'Administrator reboot request is pending')
            check('pending_'+phase+'_kept_management_and_receipt',management()==original_management and power.read_bytes()==raw)
        raw=receipt('prepared',0);result=cli('plan',package)
        check('expired_unsubmitted_confirmation_is_historical',result['installed'] is False and power.read_bytes()==raw)
    finally:
        if previous is None:power.unlink()
        else:power.write_bytes(previous);power.chmod(0o600)
    privacy=Path('/etc/mmdvm-dmr/.RFPrivacy.pending');check('no_real_privacy_transaction_in_fixture',not privacy.exists())
    privacy.write_bytes(b'synthetic-pending-journal')
    try:cli('plan',package,1,'Privacy configuration recovery is pending');cli('install',package,1,'Privacy configuration recovery is pending')
    finally:privacy.unlink()
    check('privacy_pending_rejects_before_management_stop',management()==original_management and core_unchanged())
    # A harmless sleep unit tests the real systemd busy path. Verify the exact
    # override before starting; never run the image's actual reboot command.
    override_dir=Path('/run/systemd/system/'+POWER_UNIT+'.d')
    override=override_dir/'90-runtime-test.conf'
    check('no_preexisting_power_unit_override',not override_dir.exists())
    # A drop-in is required: /etc's base unit outranks /run's base unit.
    # Clearing ExecStart prevents retaining the image's real reboot command.
    dummy=b'[Service]\nExecStart=\nExecStart=/usr/bin/sleep 120\nTimeoutStartSec=180\n'
    override_dir.mkdir();override.write_bytes(dummy);override.chmod(0o644)
    def systemctl(*args):return subprocess.run(['/usr/bin/systemctl',*args],check=True,capture_output=True,text=True,timeout=15)
    try:
        systemctl('daemon-reload');description=systemctl('show',POWER_UNIT,'--property=FragmentPath,DropInPaths,ExecStart').stdout
        print('DMR_PRIVATE_DUMMY_UNIT='+description,flush=True)
        check('dummy_power_override_has_only_sleep_command','DropInPaths='+str(override) in description and description.count('argv[]=')==1 and 'argv[]=/usr/bin/sleep 120 ;' in description)
        systemctl('start','--no-block',POWER_UNIT)
        fixture['wait'](lambda:backend.power_state()['ActiveState']=='activating',seconds=20)
        cli('plan',package,1,'Power task is active or its state is unknown');cli('install',package,1,'Power task is active or its state is unknown')
        check('actual_busy_systemd_power_task_keeps_management_and_radio',management()==original_management and core_unchanged())
    finally:
        # The uniquely marked test VM owns this exact override.
        if override.read_bytes()!=dummy:raise ValueError('Dummy power override changed')
        systemctl('stop',POWER_UNIT);override.unlink();override_dir.rmdir();systemctl('daemon-reload')
    result=cli('plan',package)
    check('successful_plan_is_noninstalling',result['planned'] and not result['installed'] and store.inspect()['identity']==baseline and store.state()['floor']==initial)
    result=cli('install',package)
    check('installed_command_updates_only_runtime',result['installed'] and store.inspect()['identity']!=baseline and store.state()['floor']==initial+1 and core_unchanged())
    check('device_binding_durable_and_private',(store.state_dir/'device.json').is_file() and (store.state_dir/'device.json').stat().st_mode&0o777==0o600)
    result=cli('recover');check('explicit_recovery_after_commit_keeps_runtime',result['recovered'] is False and store.state()['floor']==initial+1)
    result=cli('rollback');check('installed_command_rollback_keeps_sequence',result['rolled_back'] and store.inspect()['identity']==baseline and store.state()['floor']==initial+1 and core_unchanged())
    check('original_admin_still_logs_in',fixture['account_hash']()==users and fixture['request']('/api/login',fixture['ACCOUNT'])[0]==200)
    check('no_staged_inputs_or_recovery_journals',not list(store.state_dir.glob('.input-*.zip')) and not guard.journal.exists() and store.state()['job'] is None)
    full=fixture['main']();check('full_library_fault_injection_regression_passed',full['passed']);checks.update(full['checks'])
    return {'passed':all(checks.values()),'checks':checks,'device':profile,'initial_floor':initial,'final_floor':store.state()['floor'],'scope':'Installed fixed production CLI and strict device/power admission, followed by full library faults in NIC-less ARM64 kernel/systemd','physical_device_or_rf_test':False}
if __name__=='__main__':
    try:result=main()
    except Exception as error:
        import traceback
        traceback.print_exc();result={'passed':False,'checks':{**checks,**fixture.get('checks',{})},'error_type':type(error).__name__}
        for path in work.glob('*.log'):
            print('DMR_PRIVATE_CLI_LOG='+path.name,flush=True);print(path.read_text(errors='replace')[-8000:],flush=True)
    print('DMR_RUNTIME_VM_SELFTEST='+json.dumps(result),flush=True)
    Path('/var/lib/dmr-runtime-production-result.json').write_text(json.dumps(result)+'\n')
    subprocess.run(['systemctl','poweroff'],check=False)
