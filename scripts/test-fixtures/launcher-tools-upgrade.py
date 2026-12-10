"""Atomic five-file tool cohort upgrade, only inside this marked no-NIC guest."""
import hashlib,json,os,platform,stat,subprocess,sys,uuid
from pathlib import Path
if not (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
        and 'dmr.launcher_test=1' in Path('/proc/cmdline').read_text()
        and set(os.listdir('/sys/class/net'))=={'lo'}
        and all(Path('/etc/'+n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-launcher-selftest-image'))
        and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text()):
    raise SystemExit('Requires an explicitly marked disposable launcher tools guest')
import fcntl,time
sys.path.insert(0,'/usr/local/lib/dmr-runtime-migration')
import runtime_migrate as migration
migration.live_bootstrap()
from runtime_store import RuntimeStore,exchange,sync
from runtime_lifecycle import RuntimeLifecycle
fixture=Path('/usr/local/lib/dmr-launcher-fixture');tools=Path('/usr/local/lib/dmr-runtime-migration')
expected=json.loads((fixture/'tools.json').read_text())
def hashes(folder):
    if {p.name for p in folder.iterdir()}!=set(expected['before']):raise ValueError('Unexpected tool contents')
    result={}
    for p in folder.iterdir():
        s=p.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_nlink!=1 or stat.S_IMODE(s.st_mode)!=0o644:raise ValueError('Unsafe tool cohort')
        result[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    return result
store=RuntimeStore('/');guard=RuntimeLifecycle(store)
with store.lock(),guard.package_locks():
    fd=os.open('/run/lock/dmr-config.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_nlink!=1 or s.st_mode&0o022:raise ValueError('Unsafe config lock')
        deadline=time.monotonic()+10
        while True:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise
                time.sleep(.02)
        store._admit(store.state());guard.power_idle()
        if guard.load() is not None:raise ValueError('Management recovery pending')
        before=hashes(tools)
        if before!=expected['before']:raise ValueError('Legacy cohort differs')
        for p in Path('/proc').glob('[0-9]*'):
            if int(p.name)==os.getpid():continue
            try:cmd=(p/'cmdline').read_bytes()
            except (FileNotFoundError,PermissionError,ProcessLookupError):continue
            if b'/usr/local/sbin/dmr-runtime-migrate' in cmd or b'runtime_migrate.py' in cmd:raise ValueError('Other migration process is present')
        values,radio=guard.snapshot();version=guard.backend.version();accounts=guard.accounts()
        protected={n:v for n,v in guard.fingerprints().items() if not n.startswith('var/lib/dmr-dashboard/auth.sqlite')}
        staged=tools.with_name('.dmr-runtime-tools-'+uuid.uuid4().hex);staged.mkdir(mode=0o755)
        for name in expected['after']:
            data=(fixture/'new-tools'/name).read_bytes()
            if hashlib.sha256(data).hexdigest()!=expected['after'][name]:raise ValueError('Candidate tool changed')
            compile(data,name,'exec')
            target=staged/name
            with target.open('xb') as f:f.write(data);os.fchmod(f.fileno(),0o644);f.flush();os.fsync(f.fileno())
        sync(staged);sync(tools.parent);swapped=False
        try:
            exchange(tools.parent,tools.name,staged.name);swapped=True
            if hashes(tools)!=expected['after'] or hashes(staged)!=before:raise ValueError('Atomic cohort verification differs')
            code="import sys;sys.path.insert(0,'/usr/local/lib/dmr-runtime-migration');import runtime_migrate as m;m.live_bootstrap();assert hasattr(m.RuntimeStore,'launcher_normalization');print('ready')"
            subprocess.run(['/usr/bin/python3','-I','-B','-c',code],check=True,capture_output=True,timeout=20)
            if guard.snapshot()!=(values,radio) or guard.backend.version()!=version or guard.accounts()!=accounts or {n:v for n,v in guard.fingerprints().items() if not n.startswith('var/lib/dmr-dashboard/auth.sqlite')}!=protected:raise ValueError('Protected live state changed')
        except BaseException:
            if swapped and hashes(tools)==expected['after'] and hashes(staged)==before:exchange(tools.parent,tools.name,staged.name)
            raise
        result={'tools_upgraded':True,'atomic_cohort_verified':True,'management_and_radio_instances_preserved':True,'accounts_and_config_preserved':True,'old_cohort_retained':staged.name}
        (fixture/'tools-upgrade.json').write_text(json.dumps(result)+'\n');print(json.dumps(result))
    finally:os.close(fd)
