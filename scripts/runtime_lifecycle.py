"""Quiesce only Web management around a frozen-library transaction.

No reboot, modem, radio-service stop or firmware operations exist in this module.
The outer RuntimeStore owns the global update lock for this entire context.
"""
from contextlib import contextmanager
import ctypes as C
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time
import uuid
from runtime_bundle import digest, regular, strict_json
from runtime_store import RuntimeStoreError, sync
try:
    import fcntl
except ImportError:fcntl=None

MANAGED=('dmr-control.service','dmr-dashboard.service')
RADIO=('mmdvm-dmr-host.service','mmdvm-dmr-gateway.service')
WARM=('dmr-app-recover.service','mosquitto.service')
STATIC_DEPENDENCIES=('sysinit.target','system.slice','-.mount','tmp.mount')
POWER_UNIT='dmr-system-reboot.service'
POWER_PROPERTIES=('Id','LoadState','ActiveState','SubState','MainPID','ControlPID','NeedDaemonReload','Job')
DEFINITIONS={'dmr-control.service':'b8049953a314ec57fc8b42b58834110682f9864c3c1e92db327718450130b694',
             'dmr-dashboard.service':'7638cd73496fbb1b84414026e6cc78593ac891830d5358e3ee287941fc982662'}
PROPERTIES=('Id','LoadState','ActiveState','SubState','MainPID','ControlPID','NRestarts','InvocationID','KillMode','FragmentPath','DropInPaths','NeedDaemonReload','Job','RequiredBy','BoundBy','ConsistsOf','PropagatesStopTo','UpheldBy','TriggeredBy','OnFailure','OnSuccess','RefuseManualStop','Requires','Wants','BindsTo','Requisite','Upholds','Conflicts','ConflictedBy')
PRIVATE=('etc/mmdvm-dmr/settings.json','etc/mmdvm-dmr/Host.ini','etc/mmdvm-dmr/Gateway.ini','etc/mmdvm-dmr/RFPrivacy.key','etc/mmdvm-dmr/Privacy.json','etc/mmdvm-dmr/configured','var/lib/dmr-dashboard/auth.sqlite','var/lib/dmr-dashboard/auth.sqlite-wal','var/lib/dmr-dashboard/auth.sqlite-shm','etc/dmr-updates/release-ed25519.der','etc/dmr-updates/bootstrap.json','etc/dmr-updates/channel.json','var/lib/dmr-updates/state.json','usr/lib/dmr-updater/factory-application.json')
ENTRIES={'/usr/lib/dmr-updater/entry.py','/usr/lib/dmr-updater/system-entry.py','/usr/local/sbin/dmr-app-update','/usr/local/sbin/dmr-system-update'}
MODULES={'dmr_dashboard.update_worker','dmr_dashboard.system_updates','dmr_dashboard.update_channel','dmr_dashboard.power'}

class LifecycleError(RuntimeStoreError):pass

def number(value):return isinstance(value,str) and bool(re.fullmatch('[0-9]{1,19}',value))

def radio_identity(values):
    result={}
    for unit in RADIO:
        v=values[unit]
        if v.get('LoadState')!='loaded' or v.get('ActiveState')!='active' or v.get('SubState')!='running' or not number(v.get('MainPID')) or int(v['MainPID'])==0 or v.get('ControlPID')!='0' or not number(v.get('NRestarts')) or not re.fullmatch('[0-9a-f]{32}',v.get('InvocationID','')):raise LifecycleError('Voice service identity is unavailable')
        result[unit]={k:v[k] for k in ('MainPID','InvocationID','NRestarts')}
    return result

@contextmanager
def references():
    # Independent binding: never import a partly replaced frozen/application tree.
    # systemd v257 sd-bus.h and Manager RefUnit/UnrefUnit, same connection lifetime.
    class BusError(C.Structure):_fields_=[('name',C.c_char_p),('message',C.c_char_p),('need_free',C.c_int)]
    lib=C.CDLL('libsystemd.so.0');bus=C.c_void_p();held=[]
    lib.sd_bus_open_system.argtypes=[C.POINTER(C.c_void_p)];lib.sd_bus_open_system.restype=C.c_int
    lib.sd_bus_set_method_call_timeout.argtypes=[C.c_void_p,C.c_uint64];lib.sd_bus_set_method_call_timeout.restype=C.c_int
    lib.sd_bus_call_method.argtypes=[C.c_void_p,C.c_char_p,C.c_char_p,C.c_char_p,C.c_char_p,C.POINTER(BusError),C.POINTER(C.c_void_p),C.c_char_p];lib.sd_bus_call_method.restype=C.c_int
    lib.sd_bus_error_free.argtypes=[C.POINTER(BusError)];lib.sd_bus_error_free.restype=None
    lib.sd_bus_close.argtypes=[C.c_void_p];lib.sd_bus_close.restype=None
    lib.sd_bus_unref.argtypes=[C.c_void_p];lib.sd_bus_unref.restype=C.c_void_p
    def call(method,unit):
        error=BusError()
        try:
            if lib.sd_bus_call_method(bus,b'org.freedesktop.systemd1',b'/org/freedesktop/systemd1',b'org.freedesktop.systemd1.Manager',method,C.byref(error),None,b's',C.c_char_p(unit.encode()))<0:raise LifecycleError('Management unit reference failed')
        finally:lib.sd_bus_error_free(C.byref(error))
    try:
        if lib.sd_bus_open_system(C.byref(bus))<0 or lib.sd_bus_set_method_call_timeout(bus,5000000)<0:raise LifecycleError('Management system bus is unavailable')
        for unit in MANAGED:call(b'RefUnit',unit);held.append(unit)
        yield
    finally:
        try:
            for unit in reversed(held):
                try:call(b'UnrefUnit',unit)
                except (OSError,ValueError):pass
        finally:
            if bus.value:lib.sd_bus_close(bus);lib.sd_bus_unref(bus)

class SystemdManagement:
    def __init__(self,runner=subprocess.run):self.runner=runner
    def _run(self,args):
        return self.runner(['/usr/bin/systemctl',*args],check=True,capture_output=True,text=True,timeout=40,env={'PATH':'/usr/bin:/bin','LANG':'C'}).stdout
    def state(self,unit):
        if unit not in (*MANAGED,*RADIO,*WARM):raise LifecycleError('Unknown runtime migration service')
        raw=self._run(['show','--no-pager','--property='+','.join(PROPERTIES),'--',unit])
        if len(raw)>32768:raise LifecycleError('Management state exceeds limit')
        values={}
        for line in raw.splitlines():
            key,separator,value=line.partition('=')
            if not separator or key in values:raise LifecycleError('Invalid management state')
            values[key]=value
        if set(values)!=set(PROPERTIES):raise LifecycleError('Incomplete management state')
        return values
    def common(self,unit):
        if unit not in STATIC_DEPENDENCIES:raise LifecycleError('Unknown management start dependency')
        raw=self._run(['show','--no-pager','--property=Id,LoadState,ActiveState,NeedDaemonReload,Job','--',unit])
        values=dict(line.split('=',1) for line in raw.splitlines() if '=' in line)
        if set(values)!={'Id','LoadState','ActiveState','NeedDaemonReload','Job'}:raise LifecycleError('Incomplete start dependency state')
        return values
    def power_state(self):
        # Query only: absent units are valid, but errors/incomplete state are not.
        result=self.runner(['/usr/bin/systemctl','show','--no-pager','--property='+','.join(POWER_PROPERTIES),'--',POWER_UNIT],check=False,capture_output=True,text=True,timeout=5,env={'PATH':'/usr/bin:/bin','LANG':'C'})
        if result.returncode not in (0,1) or len(result.stdout)>4096:raise LifecycleError('Power task state is unavailable')
        values={}
        for line in result.stdout.splitlines():
            key,separator,value=line.partition('=')
            if not separator or key in values:raise LifecycleError('Invalid power task state')
            values[key]=value
        if set(values)!=set(POWER_PROPERTIES) or result.returncode and values.get('LoadState')!='not-found':raise LifecycleError('Incomplete power task state')
        return values
    def stop(self,unit):
        if unit not in MANAGED:raise LifecycleError('Only management services may be stopped')
        self._run(['stop',unit])
    def start(self,unit):
        if unit not in MANAGED:raise LifecycleError('Only management services may be started')
        # RuntimeLifecycle holds references across both calls.
        self._run(['reset-failed',unit]);self._run(['start',unit])
    def references(self):return references()
    def version(self):
        c=HTTPConnection('127.0.0.1',8080,timeout=2)
        try:
            c.request('GET','/api/health');response=c.getresponse();raw=response.read(4097)
            value=strict_json(raw) if len(raw)<=4096 else None
            if response.status==200 and isinstance(value,dict) and value.get('status')=='ready' and isinstance(value.get('application_version'),str):return value['application_version']
            raise LifecycleError('Management application is not ready')
        finally:c.close()
    def fresh(self,tree,*,preflight=False,control=False):
        # Fixed source, isolated Python, and a new interpreter for every generation.
        code="""import json,sys
from pathlib import Path
root=Path(sys.argv[1]);sys.path.insert(0,str(root))
from dmr_dashboard import update_worker as worker,system_updates
if any(not Path(m.__file__).is_relative_to(root) for m in (worker,system_updates)):raise ValueError('Frozen import escaped candidate')
if sys.argv[2]=='1' and hasattr(worker.SystemdServices,'preflight'):worker.SystemdServices().preflight()
if sys.argv[3]=='1' and not worker.coordinated(worker.controller_capabilities()):raise ValueError('Controller not ready')
print(json.dumps({'schema':getattr(worker,'RECORDING_MAINTENANCE_SCHEMA',0)}))
"""
        result=self.runner(['/usr/bin/python3','-I','-B','-c',code,str(tree),'1' if preflight else '0','1' if control else '0'],check=True,capture_output=True,text=True,timeout=20,env={'PATH':'/usr/bin:/bin','LANG':'C'})
        value=strict_json(result.stdout)
        if not isinstance(value,dict) or type(value.get('schema')) is not int:raise LifecycleError('Fresh runtime probe failed')
        return value['schema']
    def restored(self,root,original,version):
        deadline=time.monotonic()+35
        while True:
            try:
                values={u:self.state(u) for u in MANAGED}
                for unit in MANAGED:
                    active=values[unit]['ActiveState']=='active'
                    if active!=original[unit]:raise LifecycleError('Management activation changed')
                    if active and (values[unit]['SubState']!='running' or not number(values[unit]['MainPID']) or int(values[unit]['MainPID'])==0):raise LifecycleError('Management process is not running')
                if original[MANAGED[0]]:self.fresh(root/'usr/lib/dmr-updater',control=True)
                if original[MANAGED[1]] and self.version()!=version:raise LifecycleError('Application version changed during runtime migration')
                return
            except (OSError,ValueError,subprocess.SubprocessError,HTTPException):
                if time.monotonic()>=deadline:raise LifecycleError('Management restoration health failed') from None
                time.sleep(0.5)

class RuntimeLifecycle:
    def __init__(self,store,*,recovery=False,backend=None,proc=None):
        self.store=store;self.root=store.root;self.backend=backend or SystemdManagement();self.recovery=recovery
        self.journal=store.state_dir/'management.json';self.proc=Path(proc or self.root/'proc')
    def save(self,value):
        path=self.store.state_dir/('.management-'+uuid.uuid4().hex)
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_CLOEXEC|os.O_NOFOLLOW,0o600)
        try:
            with os.fdopen(fd,'wb') as stream:stream.write((json.dumps(value,sort_keys=True)+'\n').encode());stream.flush();os.fsync(stream.fileno())
            os.replace(path,self.journal);sync(self.store.state_dir)
        finally:
            if path.exists():path.unlink()
    def load(self):
        if not os.path.lexists(self.journal):return None
        value=strict_json(regular(self.journal,131072,trusted=True))
        base={'schema','boot_id','managed','radio','protected','version'}
        if not isinstance(value,dict) or type(value.get('schema')) is not int or value['schema'] not in (1,2):raise LifecycleError('Invalid management recovery journal')
        expected=base|({'phase','auth_users_sha256'} if value['schema']==2 else set())
        if (set(value)!=expected or not isinstance(value['boot_id'],str) or not re.fullmatch('[0-9a-f-]{36}',value['boot_id'])
            or not isinstance(value['managed'],dict) or set(value['managed'])!=set(MANAGED) or any(type(v) is not bool for v in value['managed'].values())
            or not isinstance(value['radio'],dict) or set(value['radio'])!=set(RADIO) or value['protected'] is not None and not isinstance(value['protected'],dict)
            or value['version'] is not None and not isinstance(value['version'],str)):raise LifecycleError('Invalid management recovery journal')
        if value['schema']==2:
            phase=value['phase'];auth=value['auth_users_sha256']
            if phase not in ('prepared','quiescent','resuming') or (phase=='prepared' and auth is not None) or (phase!='prepared' and (not isinstance(auth,str) or not re.fullmatch('[0-9a-f]{64}',auth) or value['protected'] is None)):raise LifecycleError('Invalid management recovery phase')
        return value
    def accounts(self):
        # Parse a bounded memory copy, never write or checkpoint the actual DB.
        # Auth currently uses SQLite's DELETE journal mode; WAL needs a separately
        # coordinated snapshot, so unsupported journal formats fail closed.
        import sqlite3
        path=self.root/'var/lib/dmr-dashboard/auth.sqlite'
        if not os.path.lexists(path):return digest(b'dmr-auth-absent-v1')
        raw=regular(path,16*1024*1024)
        if len(raw)<100 or not raw.startswith(b'SQLite format 3\x00') or raw[18:20]!=b'\x01\x01':raise LifecycleError('Unsupported authentication database format')
        db=sqlite3.connect(':memory:')
        try:
            db.deserialize(raw);db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON')
            schema=db.execute("SELECT type,sql FROM sqlite_schema WHERE name='users'").fetchone()
            columns=db.execute('PRAGMA table_info(users)').fetchall()
            if not schema or schema[0]!='table' or not schema[1].lstrip().upper().startswith('CREATE TABLE ') or [v[1] for v in columns]!=['name','salt','password']:raise LifecycleError('Unsupported authentication account schema')
            rows=db.execute('SELECT name,salt,password FROM users ORDER BY name').fetchmany(1025)
            if len(rows)>1024 or any(any(not isinstance(v,str) or len(v)>2048 for v in row) for row in rows):raise LifecycleError('Authentication account data exceeds limits')
            return digest(json.dumps({'schema':schema[1],'columns':columns,'rows':rows},sort_keys=True,separators=(',',':')).encode())
        except sqlite3.Error:raise LifecycleError('Authentication account validation failed') from None
        finally:db.close()
    def resumed_auth_only(self,journal,current,*,crossed_boot=False):
        allowed_phase=journal.get('phase')=='resuming' or (crossed_boot and journal.get('phase')=='quiescent')
        if journal.get('schema')!=2 or not allowed_phase or journal.get('auth_users_sha256') is None:return False
        previous=journal['protected'];name='var/lib/dmr-dashboard/auth.sqlite'
        if {k for k in set(previous)|set(current) if previous.get(k)!=current.get(k)}!={name}:return False
        if previous.get(name) is None or current.get(name) is None:return False
        if any(previous[name].get(k)!=current[name].get(k) for k in ('uid','gid','mode')):return False
        return self.accounts()==journal['auth_users_sha256']
    def snapshot(self):
        self.store.path('etc/systemd/system')
        values={u:self.backend.state(u) for u in (*MANAGED,*RADIO,*WARM)}
        for unit,v in values.items():
            if v.get('Id')!=unit or v.get('LoadState')!='loaded' or v.get('NeedDaemonReload')!='no' or v.get('Job') not in ('','0'):raise LifecycleError('Services are not in a stable loaded state')
        identity=radio_identity(values)
        for unit in MANAGED:
            v=values[unit];path=self.root/'etc/systemd/system'/unit
            if digest(regular(path,32768,trusted=True))!=DEFINITIONS[unit] or v.get('FragmentPath')!='/etc/systemd/system/'+unit or v.get('DropInPaths') or v.get('KillMode')!='control-group' or v.get('RefuseManualStop')!='no':raise LifecycleError('Management unit definition differs')
            if v.get('ActiveState') not in ('active','inactive','failed') or v.get('ControlPID')!='0' or not number(v.get('MainPID')):raise LifecycleError('Management service is transitioning')
            if v['ActiveState']=='active' and (v.get('SubState')!='running' or int(v['MainPID'])==0):raise LifecycleError('Management process is unavailable')
            if v['ActiveState']!='active' and int(v['MainPID'])!=0:raise LifecycleError('Stopped management service still has a process')
            if any(v.get(k) for k in ('RequiredBy','BoundBy','ConsistsOf','PropagatesStopTo','UpheldBy','TriggeredBy','OnFailure','OnSuccess','BindsTo','Requisite','Upholds')):raise LifecycleError('Management stop or activation dependencies are unsafe')
            required=set(v.get('Requires','').split());wanted=set(v.get('Wants','').split())
            if WARM[0] not in required or required-set((*STATIC_DEPENDENCIES,WARM[0])) or wanted-set((*STATIC_DEPENDENCIES,WARM[1])):raise LifecycleError('Management start dependencies differ')
            if any(set(v.get(k,'').split())-{'shutdown.target'} for k in ('Conflicts','ConflictedBy')):raise LifecycleError('Management start conflicts are unsafe')
        if values[WARM[0]].get('ActiveState')!='active' or values[WARM[0]].get('SubState')!='exited' or values[WARM[1]].get('ActiveState')!='active':raise LifecycleError('Management start dependencies must already be active')
        for unit in STATIC_DEPENDENCIES:
            v=self.backend.common(unit)
            if v.get('Id')!=unit or v.get('LoadState')!='loaded' or v.get('ActiveState')!='active' or v.get('NeedDaemonReload')!='no' or v.get('Job') not in ('','0'):raise LifecycleError('Static management start dependency is not active')
        return values,identity
    def fingerprints(self):
        result={}
        for name in PRIVATE:
            path=self.root/name
            if not os.path.lexists(path):result[name]=None;continue
            data=regular(path,16*1024*1024);info=path.lstat()
            result[name]={'sha256':digest(data),'uid':info.st_uid,'gid':info.st_gid,'mode':stat.S_IMODE(info.st_mode)}
        return result
    def drain(self):
        deadline=time.monotonic()+16;quiet=0
        while quiet<2:
            busy=False
            for directory in self.proc.iterdir():
                if not directory.name.isdecimal() or int(directory.name)==os.getpid():continue
                try:
                    if directory.stat().st_uid!=0:continue
                    raw=(directory/'cmdline').read_bytes()
                    if len(raw)>131072:raise LifecycleError('Worker command line exceeds limit')
                    args=[v.decode('utf-8','replace') for v in raw.split(b'\0') if v]
                except (FileNotFoundError,ProcessLookupError):continue
                if any(v in ENTRIES for v in args) or any(args[n]=='-m' and args[n+1] in MODULES for n in range(len(args)-1)):busy=True;break
            quiet=0 if busy else quiet+1
            if time.monotonic()>=deadline:raise LifecycleError('Old maintenance workers have not drained')
            if quiet<2:time.sleep(0.1)
    def power_idle(self):
        # The global update/config locks are already held. A submitted reboot
        # may outlive its confirmation deadline, so queued/rebooting requests
        # from this boot always require inspection, never an automatic retry.
        state=self.backend.power_state()
        if (set(state)!=set(POWER_PROPERTIES) or state['Id']!=POWER_UNIT
            or state['LoadState'] not in ('loaded','not-found')
            or (state['ActiveState'],state['SubState']) not in (('inactive','dead'),('failed','failed'))
            or state['MainPID']!='0' or state['ControlPID']!='0'
            or state['NeedDaemonReload']!='no' or state['Job'] not in ('','0')):
            raise LifecycleError('Power task is active or its state is unknown')
        self.store.path('var/lib/dmr-updates')
        path=self.root/'var/lib/dmr-updates/power-request.json'
        if not os.path.lexists(path):return
        try:value=strict_json(regular(path,8192,trusted=True,secret=True))
        except ValueError:raise LifecycleError('Power request requires inspection') from None
        fields={'schema','id','phase','boot_id','created','expires_uptime','confirmation_digest','receipt_digest','expected_services'}
        base=(*MANAGED,*RADIO)
        if (not isinstance(value,dict) or set(value)!=fields or type(value['schema']) is not int or value['schema']!=1
            or not isinstance(value['id'],str) or not re.fullmatch('[0-9a-f]{32}',value['id'])
            or value['phase'] not in ('prepared','queued','rebooting','failed')
            or not isinstance(value['boot_id'],str) or not re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',value['boot_id'])
            or any(type(value[k]) not in (int,float) or not 0<=value[k]<1e12 for k in ('created','expires_uptime'))
            or any(not isinstance(value[k],str) or not re.fullmatch('[0-9a-f]{64}',value[k]) for k in ('confirmation_digest','receipt_digest'))
            or not isinstance(value['expected_services'],list) or any(not isinstance(v,str) for v in value['expected_services'])
            or not set(base)<=set(value['expected_services']) or len(value['expected_services'])!=len(set(value['expected_services']))
            or set(value['expected_services'])-set((*base,'dmr-oled.service','netdata.service','dmr-recording.service'))):
            raise LifecycleError('Power request requires inspection')
        boot=(self.root/'proc/sys/kernel/random/boot_id').read_text().strip()
        if not re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',boot):raise LifecycleError('Boot identity unavailable')
        if value['boot_id']==boot and (value['phase'] in ('queued','rebooting') or value['phase']=='prepared' and time.monotonic()<value['expires_uptime']):
            raise LifecycleError('Administrator reboot request is pending')
    def health(self,phase,tree):
        expected=self.store.inspect(tree)['metadata'].get('recording_maintenance_schema',0)
        return self.backend.fresh(tree,preflight=True)==expected
    def __call__(self):return self.hold()
    @contextmanager
    def package_locks(self):
        if fcntl is None:raise LifecycleError('Linux package locks are required')
        self.store.path('var/lib/dpkg');held=[]
        try:
            for name in ('lock-frontend','lock'):
                fd=os.open(self.root/'var/lib/dpkg'/name,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,0o600)
                held.append(fd);info=os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o022:raise LifecycleError('Unsafe system package lock')
                try:fcntl.lockf(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:raise LifecycleError('System package maintenance is busy') from None
            yield
        finally:
            for fd in reversed(held):os.close(fd)
    @contextmanager
    def hold(self):
        with self.package_locks(),self._hold():yield
    @contextmanager
    def _hold(self):
        if fcntl is None:raise LifecycleError('Linux management locks are required')
        fd=os.open(self.root/'run/lock/dmr-config.lock',os.O_RDWR|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o022:raise LifecycleError('Unsafe configuration lock')
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise LifecycleError('Configuration is busy') from None
            state=self.store.state();self.store._admit({**state,'job':None} if self.recovery else state)
            self.power_idle()
            old=self.load()
            if old is not None and not self.recovery:raise LifecycleError('Interrupted management pause requires recovery')
            values,identity=self.snapshot()
            if old is None and values[MANAGED[0]]['ActiveState']=='active':
                self.store.inspect()
                # Readers take only the configuration lock. Keep the outer
                # update lock while probing coordinated writer capabilities.
                fcntl.flock(fd,fcntl.LOCK_UN)
                try:self.backend.fresh(self.store.library,control=True)
                finally:
                    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:raise LifecycleError('Configuration became busy during admission probe') from None
            boot=(self.root/'proc/sys/kernel/random/boot_id').read_text().strip()
            if not re.fullmatch('[0-9a-f-]{36}',boot):raise LifecycleError('Boot identity unavailable')
            journal=old or {'schema':2,'phase':'prepared','auth_users_sha256':None,'boot_id':boot,'managed':{u:values[u]['ActiveState']=='active' for u in MANAGED},'radio':identity,'protected':None,'version':self.backend.version() if values[MANAGED[1]]['ActiveState']=='active' else None}
            if old and old['boot_id']==boot and identity!=old['radio']:raise LifecycleError('Voice instance changed during interrupted migration')
            # Keep the old boot evidence durable until protected data is checked.
            # A failed recovery must not turn a cross-boot retry into same-boot
            # admission or acknowledge a changed authentication database.
            crossed_boot=old is not None and old['boot_id']!=boot
            with self.backend.references():
                self.save(journal)
                try:
                    for unit in reversed(MANAGED):self.backend.stop(unit)
                    for unit in MANAGED:
                        v=self.backend.state(unit)
                        if v['ActiveState'] not in ('inactive','failed') or v['MainPID']!='0' or v['ControlPID']!='0':raise LifecycleError('Management admission did not stop')
                    self.drain()
                    protected=self.fingerprints()
                    if journal['protected'] is not None and protected!=journal['protected'] and not self.resumed_auth_only(journal,protected,crossed_boot=crossed_boot):raise LifecycleError('Protected configuration changed during migration')
                    journal.update(schema=2,phase='quiescent',auth_users_sha256=self.accounts(),protected=protected,boot_id=boot,radio=identity);self.save(journal)
                    try:yield
                    finally:
                        # Recover inside the existing store lock and quiet window.
                        if self.store.state()['job'] is not None:self.store._recover_locked()
                finally:
                    # On unknown state leave management paused and journal intact.
                    # An explicit recovery can retry, while voice is never restarted.
                    if self.store.state()['job'] is not None:raise LifecycleError('Runtime recovery is still required')
                    self.power_idle()
                    _,current_radio=self.snapshot()
                    if current_radio!=journal['radio']:raise LifecycleError('Voice instance changed; management pause retained')
                    if journal['protected'] is not None and self.fingerprints()!=journal['protected']:raise LifecycleError('Protected configuration differs; management pause retained')
                    # All coordinated writes still need the outer update lock.
                    # Release only the configuration lock so health readers and
                    # controller capability probes can run during restoration.
                    if journal['protected'] is not None:
                        journal['phase']='resuming';self.save(journal)
                    fcntl.flock(fd,fcntl.LOCK_UN)
                    for unit in MANAGED:
                        if journal['managed'][unit]:self.backend.start(unit)
                    self.backend.restored(self.root,journal['managed'],journal['version'])
                    if radio_identity({u:self.backend.state(u) for u in RADIO})!=journal['radio']:raise LifecycleError('Voice instance changed after management restore')
                    self.journal.unlink();sync(self.store.state_dir)
        finally:os.close(fd)