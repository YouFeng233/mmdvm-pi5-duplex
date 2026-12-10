#!/usr/bin/python3
"""Recover the retained real failure, then continue full migration/SIGKILL tests."""
import json,os,platform,runpy,subprocess,sys,time
from pathlib import Path

def authorized():
    return (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
            and all(x in Path('/proc/cmdline').read_text() for x in ('dmr.runtime_migration_recovery_test=1','dmr.runtime_migration_test=1'))
            and set(os.listdir('/sys/class/net'))=={'lo'}
            and all(Path('/etc/'+n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-runtime-migration-selftest-image','dmr-runtime-recovery-selftest-image'))
            and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
if __name__=='__main__' and not authorized():raise SystemExit('Requires an explicitly marked disposable ARM64 runtime recovery guest')
sys.path.insert(0,'/usr/local/lib/dmr-runtime-migration')
checks={}
def check(name,value):
    checks[name]=bool(value);print('DMR_RECOVERY_CHECK='+json.dumps({name:bool(value)}),flush=True)
    if not value:raise RuntimeError(name)
def main():
    from runtime_store import RuntimeStore
    from runtime_lifecycle import RuntimeLifecycle,SystemdManagement,RADIO,radio_identity
    fixture=runpy.run_path('/usr/local/lib/dmr-runtime-fixture/full-migration-guest.py',run_name='runtime_helpers')
    store=RuntimeStore('/');backend=SystemdManagement();guard=RuntimeLifecycle(store,recovery=True,backend=backend)
    fixture['wait'](lambda:backend.version());fixture['wait'](lambda:guard.snapshot())
    old=guard.load();state=store.state();active=store.inspect()['identity'];accounts=guard.accounts()
    check('actual_failed_commit_and_floor1_preserved',state['floor']==1 and state['job'] is None and state['rollback'] is not None)
    check('old_management_journal_retained',old is not None and old['phase']=='resuming')
    check('actual_new_boot_observed',old['boot_id']!=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
    proof=json.loads(Path('/usr/local/lib/dmr-runtime-fixture/legacy-journal-adaptation.json').read_text())
    check('legacy_format_adaptation_has_independent_account_proof',proof['independent_account_baseline_verified'] and proof['auth_database_bytes_unchanged'])
    radio=radio_identity({u:backend.state(u) for u in RADIO})
    result=store.recover(guard=guard)
    check('recovery_keeps_already_committed_runtime',result['recovered'] is False and store.inspect()['identity']==active)
    check('recovery_management_ready',backend.version()==old['version'] and not guard.journal.exists())
    check('recovery_preserves_accounts',guard.accounts()==accounts)
    check('recovery_preserves_current_boot_radio_instances',radio_identity({u:backend.state(u) for u in RADIO})==radio)
    normal=RuntimeLifecycle(store,backend=backend)
    store.rollback(guard=normal,health=normal.health)
    legacy=json.loads(Path('/usr/local/lib/dmr-runtime-fixture/legacy-code.json').read_text())
    check('explicit_rollback_restores_precise_13_legacy_files',fixture['library_hashes']()==legacy['files_sha256'])
    check('explicit_rollback_keeps_floor1',store.state()['floor']==1)
    check('rollback_accounts_unchanged',normal.accounts()==accounts)
    check('rollback_radio_instances_unchanged',radio_identity({u:backend.state(u) for u in RADIO})==radio)
    full=fixture['main']()
    check('continued_full_migration_and_sigkill_tests_passed',full['passed'])
    return {'passed':all(checks.values()) and full['passed'],'checks':{**checks,**full['checks']},'scope':'Actual retained lab failure recovery, followed by full migration/rollback/SIGKILL in NIC-less ARM64 kernel/systemd','legacy_schema1_adapted_with_independent_account_proof':True,'physical_device_or_rf_test':False}
if __name__=='__main__':
    try:result=main()
    except Exception as error:
        import traceback
        traceback.print_exc();result={'passed':False,'checks':checks,'error_type':type(error).__name__}
        for path in Path('/run/dmr-runtime-selftest').glob('*worker.log'):
            print('DMR_PRIVATE_WORKER_LOG='+path.name,flush=True);print(path.read_text(errors='replace')[-16000:],flush=True)
        subprocess.run(['systemctl','status','dmr-control','dmr-dashboard','mmdvm-dmr-host','mmdvm-dmr-gateway','--no-pager'],check=False)
    print('DMR_RUNTIME_VM_SELFTEST='+json.dumps(result),flush=True)
    Path('/var/lib/dmr-runtime-recovery-result.json').write_text(json.dumps(result)+'\n')
    subprocess.run(['systemctl','poweroff'],check=False)