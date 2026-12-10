#!/usr/bin/python3
"""Precise old frozen code, actual systemd, and SIGKILL in a NIC-less clone."""
import hashlib,json,os,platform,signal,subprocess,sys,time
from pathlib import Path

def authorized():
    return (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
            and 'dmr.runtime_migration_test=1' in Path('/proc/cmdline').read_text()
            and set(os.listdir('/sys/class/net'))=={'lo'}
            and all(Path('/etc/'+n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-runtime-migration-selftest-image'))
            and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
if __name__=='__main__' and not authorized():raise SystemExit('Requires an explicitly marked disposable ARM64 runtime migration guest')

sys.path.insert(0,'/usr/local/lib/dmr-runtime-migration')
FIXTURE=Path('/usr/local/lib/dmr-runtime-fixture');WORK=Path('/run/dmr-runtime-selftest')
checks={}
def check(name,value):
    checks[name]=bool(value);print('DMR_RUNTIME_CHECK='+json.dumps({name:bool(value)}),flush=True)
    if not value:raise RuntimeError(name)
def wait(fn,seconds=240):
    deadline=time.monotonic()+seconds;last=None
    while time.monotonic()<deadline:
        try:
            result=fn()
            if result:return result
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            last=type(error).__name__+': '+str(error)
            if isinstance(error,subprocess.CalledProcessError):last+=': '+str(error.stderr)[:800]
        time.sleep(1)
    raise RuntimeError('Condition timed out: '+str(last))
def library_hashes():
    from runtime_bundle import PATHS
    return {n:hashlib.sha256((Path('/')/n).read_bytes()).hexdigest() for n in PATHS}
def account_hash():
    import sqlite3
    db=sqlite3.connect('file:/var/lib/dmr-dashboard/auth.sqlite?mode=ro',uri=True)
    try:rows=db.execute('SELECT name,salt,password FROM users ORDER BY name').fetchall()
    finally:db.close()
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()

ACCOUNT={'username':'synthetic_runtime','password':'SYNTHETIC-runtime-recovery-test-password'}
def request(path,data):
    from http.client import HTTPConnection
    connection=HTTPConnection('127.0.0.1',8080,timeout=10)
    try:
        connection.request('POST',path,json.dumps(data),{'Origin':'http://127.0.0.1:8080','Content-Type':'application/json'})
        response=connection.getresponse();raw=response.read(16385)
        if len(raw)>16384:raise ValueError('Oversized synthetic login response')
        return response.status,json.loads(raw)
    finally:connection.close()
def prepare_account():
    import sqlite3
    db=sqlite3.connect('file:/var/lib/dmr-dashboard/auth.sqlite?mode=ro',uri=True)
    try:names=[v[0] for v in db.execute('SELECT name FROM users').fetchall()]
    finally:db.close()
    if not names:check('synthetic_admin_bootstrapped_through_http',request('/api/bootstrap',ACCOUNT)[0]==200)
    else:check('only_known_synthetic_admin_present',names==[ACCOUNT['username']])
    check('synthetic_admin_initial_login',request('/api/login',ACCOUNT)[0]==200)

def worker(args):
    from runtime_store import RuntimeStore
    from runtime_lifecycle import RuntimeLifecycle,SystemdManagement
    store=RuntimeStore('/');mode=args[0];phase=args[2] if len(args)>2 else '';spawn='old-worker' in args
    backend=SystemdManagement()
    if mode=='health-fail':
        original=backend.fresh
        def fresh(tree,**kwargs):
            if Path(tree).name=='dmr-updater' and 'runtime_release' in json.loads((Path(tree)/'runtime.json').read_text()):return 99
            return original(tree,**kwargs)
        backend.fresh=fresh
    class Guard(RuntimeLifecycle):
        def drain(self):
            child=None
            try:
                if spawn:
                    log=(WORK/'old-worker.log').open('ab')
                    child=subprocess.Popen(['/usr/local/sbin/dmr-app-update','recover'],stdout=log,stderr=subprocess.STDOUT)
                    time.sleep(0.5)
                super().drain()
                if child is not None:
                    code=child.wait(timeout=3)
                    if code not in (1,75):raise ValueError('Old worker did not refuse held update lock')
                    (WORK/'old-worker-drained.json').write_text(json.dumps({'exited':True,'returncode':code,'library_schema':store.inspect()['metadata'].get('recording_maintenance_schema',0)}))
            finally:
                if child is not None and child.poll() is None:child.wait(timeout=20)
    guard=Guard(store,recovery=mode=='recover',backend=backend)
    def hook(event):
        if spawn and event=='prepared':
            result=json.loads((WORK/'old-worker-drained.json').read_text())
            if not result['exited'] or result['library_schema']!=0:raise ValueError('Old worker was not drained before preparation')
        if event==phase:
            (WORK/'kill-point.json').write_text(json.dumps({'event':event,'mode':mode,'management_paused':guard.journal.exists()}))
            os.kill(os.getpid(),signal.SIGKILL)
    if mode in ('install','health-fail'):return store.install(Path(args[1]),FIXTURE/'public.der',guard=guard,health=guard.health,hook=hook)
    if mode=='rollback':return store.rollback(guard=guard,health=guard.health,hook=hook)
    if mode=='recover':return store.recover(guard=guard)
    raise ValueError('Unknown fixture worker action')

def main():
    from runtime_bundle import build
    from runtime_store import RuntimeStore
    from runtime_lifecycle import RuntimeLifecycle,SystemdManagement,radio_identity,RADIO
    WORK.mkdir(mode=0o700,exist_ok=False)
    backend=SystemdManagement();wait(lambda:backend.version())
    store=RuntimeStore('/');guard=RuntimeLifecycle(store,backend=backend)
    wait(lambda:guard.snapshot())
    offset=store.state()['floor'];baseline=store.inspect()['identity'];expected=json.loads((FIXTURE/'legacy-code.json').read_text())
    check('precise_legacy_13_code_files_match_public_baseline',library_hashes()==expected['files_sha256'])
    check('legacy_recording_schema_is_zero',store.inspect()['metadata'].get('recording_maintenance_schema',0)==0)
    check('no_recording_component_installed',not Path('/etc/systemd/system/dmr-recording.service').exists())
    prepare_account()
    core=radio_identity({u:backend.state(u) for u in RADIO});users=account_hash()
    protected={k:v for k,v in guard.fingerprints().items() if not k.startswith('var/lib/dmr-dashboard/auth.sqlite')}
    def run(mode,package=None,kill='',old=False,expected_code=0):
        args=[sys.executable,'-B',str(Path(__file__)), 'worker',mode,str(package or '-'),kill]
        if old:args.append('old-worker')
        with (WORK/(mode+'-worker.log')).open('ab') as log:result=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,timeout=180)
        if result.returncode!=expected_code:
            print('DMR_PRIVATE_UNEXPECTED_WORKER='+mode,flush=True)
            print((WORK/(mode+'-worker.log')).read_text(errors='replace')[-16000:],flush=True)
        check(mode+'_'+(kill or 'normal')+'_exit_expected',result.returncode==expected_code)
        return result
    def package(seq):
        seq+=offset
        path=WORK/('runtime-'+str(seq)+'.zip')
        result=build(FIXTURE/'new-factory',FIXTURE/'key.pem',path,'0.1.2-dev.'+str(seq),seq,[{'compatible':'raspberrypi,5-model-b','architecture':'arm64','os_id':'debian','os_major':'13'}])
        check('signed_runtime_package_'+str(seq),result['signed'] and not result['installed']);return path
    def restored(label,identity):
        wait(lambda:backend.version())
        check(label+'_library_identity',store.inspect()['identity']==identity)
        check(label+'_voice_instances_unchanged',radio_identity({u:backend.state(u) for u in RADIO})==core)
        check(label+'_management_pause_cleared',not guard.journal.exists() and store.state()['job'] is None)
        check(label+'_account_rows_unchanged',account_hash()==users)
        check(label+'_real_admin_login',request('/api/login',ACCOUNT)[0]==200)
        check(label+'_config_trust_app_floor_unchanged',{k:v for k,v in guard.fingerprints().items() if not k.startswith('var/lib/dmr-dashboard/auth.sqlite')}==protected)
    # First actual migration must drain an old worker blocked on the same lock.
    run('install',package(1),old=True);active=store.inspect()['identity']
    check('first_install_changed_library',active!=baseline)
    check('old_worker_drained_before_library_swap',json.loads((WORK/'old-worker-drained.json').read_text())['library_schema']==0)
    restored('installed',active)
    run('rollback');restored('explicit_rollback',baseline)
    check('rollback_keeps_first_installed_sequence_floor',store.state()['floor']==offset+1)
    # Candidate health failure automatically recovers inside the quiet window.
    run('health-fail',package(2),expected_code=1);restored('bad_health_recovery',baseline)
    check('bad_health_keeps_second_sequence_floor',store.state()['floor']==offset+2)
    # SIGKILL bypasses every Python finally and leaves both durable journals.
    run('install',package(3),kill='exchanged',expected_code=-signal.SIGKILL)
    check('killed_install_left_management_journal',guard.journal.exists())
    check('killed_install_left_runtime_job',store.state()['job'] is not None)
    check('killed_install_frozen_path_always_exists',Path('/usr/lib/dmr-updater/entry.py').is_file())
    check('killed_install_voice_instances_unchanged',radio_identity({u:backend.state(u) for u in RADIO})==core)
    run('recover');restored('sigkill_recovery',baseline)
    check('sigkill_keeps_third_sequence_floor',store.state()['floor']==offset+3)
    # A killed explicit rollback aborts back to its pre-rollback generation.
    run('install',package(4));fourth=store.inspect()['identity'];restored('fourth_install',fourth)
    run('rollback',kill='exchanged',expected_code=-signal.SIGKILL)
    check('killed_rollback_temporarily_selected_old_library',store.inspect()['identity']==baseline)
    run('recover');restored('rollback_interruption_recovery',fourth)
    run('rollback');restored('retried_rollback',baseline)
    check('final_sequence_floor_equals_start_plus_four',store.state()['floor']==offset+4)
    check('final_13_legacy_code_files_unchanged',library_hashes()==expected['files_sha256'])
    return {'scope':'NIC-less ARM64 kernel/systemd runtime migration with exact public old code and synthetic credentials','checks':checks,'passed':all(checks.values()),'legacy_commit':expected['tag_commit'],'physical_device_or_rf_test':False,'core_instances_preserved':True,'initial_runtime_floor':offset,'final_runtime_floor':store.state()['floor']}

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='worker':
        try:print(json.dumps(worker(sys.argv[2:])))
        except Exception as error:
            import traceback
            traceback.print_exc();raise SystemExit(1)
    else:
        try:result=main()
        except Exception as error:
            import traceback
            traceback.print_exc();result={'passed':False,'checks':checks,'error_type':type(error).__name__}
            # Private diagnostic only; no keys or full configuration.
            subprocess.run(['systemctl','status','dmr-control','dmr-dashboard','mmdvm-dmr-host','mmdvm-dmr-gateway','--no-pager'],check=False)
            if WORK.exists():
                for path in WORK.glob('*worker.log'):
                    print('DMR_PRIVATE_WORKER_LOG='+path.name,flush=True);print(path.read_text(errors='replace')[-18000:],flush=True)
        print('DMR_RUNTIME_VM_SELFTEST='+json.dumps(result),flush=True)
        Path('/var/lib/dmr-runtime-selftest-result.json').write_text(json.dumps(result)+'\n')
        subprocess.run(['systemctl','poweroff'],check=False)