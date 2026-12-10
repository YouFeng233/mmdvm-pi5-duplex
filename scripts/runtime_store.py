"""Durable frozen-library transactions; deliberately has no live CLI or Web entry.

The caller must supply a maintenance guard which stops/drains management update
admission, checks device compatibility and recorder absence, and preserves voice
service identities. This storage layer alone cannot establish those conditions.
"""
from contextlib import contextmanager
import ctypes
try:
    import fcntl
except ImportError:
    fcntl=None
import json
import os
from pathlib import Path
import re
import stat
import uuid
from runtime_bundle import LIBRARY, LAUNCHERS, PATHS, MAX_FILE, digest, integer, regular, strict_json, verify, RuntimeBundleError

class RuntimeStoreError(RuntimeBundleError):pass

FILES=frozenset(n[len(LIBRARY):] for n in PATHS if n.startswith(LIBRARY))
PRESERVED=frozenset(('factory-application.json',))
SLOT=re.compile(r'\.dmr-runtime-[0-9a-f]{32}')
HEX=re.compile('[0-9a-f]{64}')
EOL_FLAG='system_launcher_eol'
SYSTEM_LAUNCHER='usr/local/sbin/dmr-system-update'
SYSTEM_LF=b'#!/bin/sh\nexec /usr/bin/python3 -B /usr/lib/dmr-updater/system-entry.py "$@"\n'
SYSTEM_CRLF=SYSTEM_LF.replace(b'\n',b'\r\n')

def sync(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:os.fsync(fd)
    finally:os.close(fd)

def exchange(parent,first,second):
    """Linux renameat2(RENAME_EXCHANGE), with no non-atomic rename fallback.

    ABI and RENAME_EXCHANGE=2: man7.org/linux/man-pages/man2/rename.2.html.
    Relative names and one directory descriptor keep both trees on one parent.
    """
    if first==second or any('/' in x or x in ('','.','..') for x in (first,second)):raise RuntimeStoreError('Invalid runtime exchange names')
    libc=ctypes.CDLL(None,use_errno=True)
    try:call=libc.renameat2
    except AttributeError:raise RuntimeStoreError('Atomic directory exchange is unavailable') from None
    call.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];call.restype=ctypes.c_int
    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        if call(fd,os.fsencode(first),fd,os.fsencode(second),2)!=0:
            code=ctypes.get_errno();raise OSError(code,'Atomic runtime exchange failed')
        os.fsync(fd)
    finally:os.close(fd)

class RuntimeStore:
    def __init__(self,root):
        if fcntl is None or os.name!='posix':raise RuntimeStoreError('Runtime transactions require Linux')
        self.root=Path(root).absolute()
        self._directory(self.root)
        self.library=self.path('usr/lib/dmr-updater');self.parent=self.library.parent
        self.state_dir=self.path('var/lib/dmr-runtime-updates',create=True,mode=0o700)
        self.state_path=self.state_dir/'state.json'

    def _directory(self,path,*,shared_lock=False):
        info=path.lstat()
        shared=(shared_lock and path==self.root/'run/lock' and bool(info.st_mode&stat.S_ISVTX))
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o022 and not shared:raise RuntimeStoreError('Unsafe runtime directory')

    def path(self,name,create=False,mode=0o755):
        path=self.root
        for item in Path(name).parts:
            if item in ('/','','.','..'):raise RuntimeStoreError('Invalid fixed runtime path')
            path=path/item
            if not os.path.lexists(path) and create:
                path.mkdir(mode=mode);sync(path.parent)
            if os.path.lexists(path):self._directory(path)
        return path

    def _file(self,path,limit=MAX_FILE):
        return regular(path,limit,trusted=True)

    @contextmanager
    def lock(self):
        # Debian's root-owned /run/lock is intentionally sticky and shared.
        # The fixed lock itself must still be root-owned, regular and private.
        directory=self.path('run')/'lock';self._directory(directory,shared_lock=True)
        fd=os.open(directory/'dmr-updates.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,0o600)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o022:raise RuntimeStoreError('Unsafe update lock')
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise RuntimeStoreError('Another maintenance operation is active') from None
            yield
        finally:os.close(fd)

    def _eol_view(self,tree):
        state=self.state()
        records=([state['job']] if state['job'] else [])+state['snapshots']
        return any(r.get(EOL_FLAG) is True and (tree==self.library and r is state['job'] or tree==self.parent/r['slot']) for r in records)

    def inspect(self,tree=None,*,normalization=None,physical=False):
        tree=Path(tree or self.library);self._directory(tree)
        entries={str(p.relative_to(tree)):p for p in tree.rglob('*')}
        required=set(FILES)|{'runtime.json','dmr_dashboard'}
        if not required<=set(entries) or set(entries)-required-PRESERVED:raise RuntimeStoreError('Unexpected frozen library contents')
        self._directory(tree/'dmr_dashboard')
        raw=self._file(tree/'runtime.json',131072);meta=strict_json(raw)
        if (not isinstance(meta,dict) or type(meta.get('schema')) is not int or meta['schema']!=1
            or meta.get('application_self_update') is not False or not isinstance(meta.get('files_sha256'),dict)
            or set(meta['files_sha256'])!=PATHS or not isinstance(meta.get('release_trust'),dict)):
            raise RuntimeStoreError('Invalid installed runtime metadata')
        schema=meta.get('recording_maintenance_schema',0)
        if type(schema) is not int or schema not in (0,1):raise RuntimeStoreError('Unknown installed recording maintenance schema')
        normalize=False if physical else self._eol_view(tree) if normalization is None else normalization
        hashes={}
        for name in sorted(PATHS):
            path=tree/name[len(LIBRARY):] if name.startswith(LIBRARY) else self.root/name
            data=self._file(path)
            if normalize and name==SYSTEM_LAUNCHER:
                if data not in (SYSTEM_LF,SYSTEM_CRLF):raise RuntimeStoreError('Unknown launcher bytes during normalization')
                expected=meta['files_sha256'][name]
                candidates=[v for v in (SYSTEM_LF,SYSTEM_CRLF) if digest(v)==expected]
                if len(candidates)!=1:raise RuntimeStoreError('Unknown launcher metadata during normalization')
                data=candidates[0]
            if digest(data)!=meta['files_sha256'][name]:raise RuntimeStoreError('Installed frozen runtime integrity differs')
            info=path.stat()
            if stat.S_IMODE(info.st_mode)!=(0o755 if name in LAUNCHERS else 0o644):raise RuntimeStoreError('Installed runtime file mode differs')
            hashes[name]=digest(data)
        release=meta.get('runtime_release')
        if release is not None and (not isinstance(release,dict) or set(release)!={'sequence','version','archive_sha256'} or not integer(release['sequence']) or not isinstance(release['version'],str) or not isinstance(release['archive_sha256'],str) or not HEX.fullmatch(release['archive_sha256'])):raise RuntimeStoreError('Invalid installed runtime release')
        preserved={};identity_data={'metadata':digest(raw),'files':hashes}
        for name in sorted(PRESERVED&set(entries)):
            data=self._file(tree/name,1024*1024);info=(tree/name).stat();record=strict_json(data)
            if (not isinstance(record,dict) or set(record)!={'schema','version','sequence','key_id','archive_sha256','files'}
                or type(record['schema']) is not int or record['schema']!=1 or not integer(record['sequence'])
                or not isinstance(record['version'],str) or not 1<=len(record['version'])<=128
                or any(not isinstance(record[k],str) or not HEX.fullmatch(record[k]) for k in ('key_id','archive_sha256'))
                or not isinstance(record['files'],dict) or not 1<=len(record['files'])<=4096 or stat.S_IMODE(info.st_mode)!=0o644):raise RuntimeStoreError('Invalid preserved factory application record')
            preserved[name]={'data':data,'gid':info.st_gid,'mode':stat.S_IMODE(info.st_mode)}
        if preserved:identity_data['preserved_metadata']={name:{'sha256':digest(v['data']),'gid':v['gid'],'mode':v['mode']} for name,v in preserved.items()}
        identity=digest(json.dumps(identity_data,sort_keys=True,separators=(',',':')).encode())
        return {'identity':identity,'metadata':meta,'floor':release['sequence'] if release else 0,'preserved':preserved}

    def state(self):
        if not os.path.lexists(self.state_path):return {'schema':1,'floor':0,'job':None,'snapshots':[],'rollback':None}
        value=strict_json(self._file(self.state_path,131072))
        if (not isinstance(value,dict) or set(value)!={'schema','floor','job','snapshots','rollback'} or type(value['schema']) is not int
            or value['schema'] not in (1,2) or not integer(value['floor']) or not isinstance(value['snapshots'],list) or len(value['snapshots'])>32):raise RuntimeStoreError('Invalid runtime transaction state')
        def shape(item,required):
            return set(item)==required or (value['schema']==2 and set(item)==required|{EOL_FLAG} and item[EOL_FLAG] is True)
        def pair(item):
            return isinstance(item,dict) and isinstance(item.get('slot'),str) and SLOT.fullmatch(item['slot']) and all(isinstance(item.get(k),str) and HEX.fullmatch(item[k]) for k in ('before','after'))
        if value['job'] is not None and (not pair(value['job']) or not shape(value['job'],{'slot','before','after','action'}) or value['job']['action'] not in ('install','rollback')):raise RuntimeStoreError('Invalid runtime transaction journal')
        if value['rollback'] is not None and (not pair(value['rollback']) or not shape(value['rollback'],{'slot','before','after'})):raise RuntimeStoreError('Invalid runtime rollback snapshot')
        seen=set()
        for item in value['snapshots']:
            if (not isinstance(item,dict) or not shape(item,{'slot','identity','status'}) or not isinstance(item['slot'],str)
                or not SLOT.fullmatch(item['slot']) or item['slot'] in seen or not isinstance(item['identity'],str) or not HEX.fullmatch(item['identity']) or item['status'] not in ('previous','aborted','retired')):raise RuntimeStoreError('Invalid runtime snapshot inventory')
            seen.add(item['slot'])
        return value

    def save(self,value):
        name=self.state_dir/('.state-'+uuid.uuid4().hex)
        fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write((json.dumps(value,sort_keys=True)+'\n').encode());stream.flush();os.fsync(stream.fileno())
            os.replace(name,self.state_path);sync(self.state_dir)
        finally:
            if name.exists():name.unlink()

    def _stage(self,verified,old,*,normalization=False):
        slot='.dmr-runtime-'+uuid.uuid4().hex;tree=self.parent/slot;tree.mkdir(mode=0o755)
        (tree/'dmr_dashboard').mkdir(mode=0o755)
        for name,data in verified.payload.items():
            if name not in LAUNCHERS:
                path=tree/name[len(LIBRARY):]
                fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o644)
                with os.fdopen(fd,'wb') as stream:
                    stream.write(data);os.fchmod(stream.fileno(),0o644);stream.flush();os.fsync(stream.fileno())
        # Historical signed-application baseline is local immutable data, never
        # replaceable from the runtime package. Keep exact bytes/group/mode.
        for name,item in old['preserved'].items():
            fd=os.open(tree/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o644)
            with os.fdopen(fd,'wb') as stream:
                stream.write(item['data']);os.fchown(stream.fileno(),-1,item['gid']);os.fchmod(stream.fileno(),item['mode']);stream.flush();os.fsync(stream.fileno())
        meta={'schema':1,'recording_maintenance_schema':1,'application_self_update':False,
              'release_trust':old['metadata']['release_trust'],'files_sha256':{name:digest(data) for name,data in verified.payload.items()},
              'runtime_release':{k:verified.manifest[k] for k in ('sequence','version')}}
        meta['runtime_release']['archive_sha256']=verified.archive_sha256
        path=tree/'runtime.json'
        with path.open('xb') as stream:
            stream.write((json.dumps(meta,sort_keys=True)+'\n').encode());os.fchmod(stream.fileno(),0o644);stream.flush();os.fsync(stream.fileno())
        sync(tree/'dmr_dashboard');sync(tree);sync(self.parent)
        return slot,self.inspect(tree,normalization=normalization)

    def launcher_normalization(self,verified):
        changed=[n for n in LAUNCHERS if verified.payload[n]!=self._file(self.root/n)]
        if not changed:return False
        if (changed!=[SYSTEM_LAUNCHER] or self._file(self.root/SYSTEM_LAUNCHER)!=SYSTEM_CRLF
            or verified.payload[SYSTEM_LAUNCHER]!=SYSTEM_LF):
            raise RuntimeStoreError('Outside updater launchers must remain byte-identical except the fixed legacy CRLF repair')
        return True

    def _mark_eol_history(self,value):
        # Earlier snapshots shared the external legacy bytes. Validate their
        # recorded identities before preserving that exact historical view.
        for item in value['snapshots']:
            backup=self.inspect(self.parent/item['slot'])
            if backup['identity']!=item['identity']:raise RuntimeStoreError('Runtime history identity differs; preserved for inspection')
            if backup['metadata']['files_sha256'][SYSTEM_LAUNCHER] not in (digest(SYSTEM_LF),digest(SYSTEM_CRLF)):
                raise RuntimeStoreError('Unknown historical launcher')
            item[EOL_FLAG]=True

    def _set_system_launcher(self,job,data,hook=lambda _:None):
        if not job.get(EOL_FLAG):return
        if data not in (SYSTEM_LF,SYSTEM_CRLF):raise RuntimeStoreError('Unknown launcher restoration bytes')
        path=self.root/SYSTEM_LAUNCHER;parent=self.path('usr/local/sbin')
        current=self._file(path);info=path.stat()
        if current not in (SYSTEM_LF,SYSTEM_CRLF) or stat.S_IMODE(info.st_mode)!=0o755:
            raise RuntimeStoreError('Launcher changed during migration; preserved for inspection')
        temporary=parent/('.dmr-launcher-'+job['slot'][len('.dmr-runtime-'):])
        if os.path.lexists(temporary):
            partial=self._file(temporary,len(SYSTEM_CRLF))
            if stat.S_IMODE(temporary.stat().st_mode) not in (0o600,0o755) or not any(v.startswith(partial) for v in (SYSTEM_LF,SYSTEM_CRLF)):
                raise RuntimeStoreError('Unknown staged launcher; preserved for inspection')
            temporary.unlink();sync(parent)
        if current==data:return
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
        with os.fdopen(fd,'wb') as stream:
            stream.write(data);os.fchown(stream.fileno(),-1,info.st_gid);os.fchmod(stream.fileno(),0o755);stream.flush();os.fsync(stream.fileno())
        sync(parent);hook('launcher_staged')
        os.replace(temporary,path);sync(parent);hook('launcher_replaced')
        if self._file(path)!=data:raise RuntimeStoreError('Launcher replacement verification failed')

    def _admit(self,value,capacity=False):
        if value['job'] is not None:raise RuntimeStoreError('Interrupted runtime migration requires recovery')
        if capacity and (len(value['snapshots'])>=32 or len(list(self.parent.glob('.dmr-runtime-*')))>=32):raise RuntimeStoreError('Runtime snapshot retention limit reached; no files removed')
        for name in ('job.json','pending.json','system-job.json'):
            if os.path.lexists(self.root/'var/lib/dmr-updates'/name):raise RuntimeStoreError('Application or system maintenance is pending')
        if os.path.lexists(self.root/'etc/mmdvm-dmr/.RFPrivacy.pending'):raise RuntimeStoreError('Privacy configuration recovery is pending')
        # First migration deliberately excludes installed recording components.
        if any(os.path.lexists(self.root/name) for name in ('etc/systemd/system/dmr-recording.service','etc/systemd/system/dmr-recording-prepare.service','run/systemd/system/dmr-recording.service','usr/lib/systemd/system/dmr-recording.service','lib/systemd/system/dmr-recording.service','usr/lib/tmpfiles.d/dmr-recording.conf','run/dmr-recording/service.sock')):raise RuntimeStoreError('Recording component must be absent for this migration')

    def install(self,package,public_key,*,guard,health,hook=lambda _:None):
        with self.lock(),guard():
            value=self.state();self._admit(value,capacity=True);old=self.inspect()
            verified=verify(package,public_key,max(value['floor'],old['floor']))
            normalize=self.launcher_normalization(verified)
            if normalize:self._mark_eol_history(value)
            slot,new=self._stage(verified,old,normalization=normalize)
            value['floor']=verified.manifest['sequence'];value['job']={'slot':slot,'before':old['identity'],'after':new['identity'],'action':'install'}
            if normalize:value['schema']=2;value['job'][EOL_FLAG]=True
            self.save(value);hook('prepared')
            if health('candidate',self.parent/slot) is not True:raise RuntimeStoreError('Candidate runtime preflight failed')
            exchange(self.parent,self.library.name,slot);hook('exchanged')
            self._set_system_launcher(value['job'],SYSTEM_LF,hook)
            if self.inspect(physical=True)['identity']!=new['identity'] or health('active',self.library) is not True:raise RuntimeStoreError('Active runtime validation failed')
            hook('validated')
            snapshot={'slot':slot,'identity':old['identity'],'status':'previous'}
            if normalize:snapshot[EOL_FLAG]=True
            value['snapshots'].append(snapshot)
            value['rollback']={k:value['job'][k] for k in ('slot','before','after',EOL_FLAG) if k in value['job']};value['job']=None;self.save(value);hook('committed')
            return {'installed':True,'floor':value['floor'],'library_sha256':new['identity']}

    def recover(self,*,guard):
        with self.lock(),guard():
            return self._recover_locked()

    def _recover_locked(self):
        # Only the lifecycle guard may call this while the store lock is held.
        value=self.state();job=value['job']
        if job is None:return {'recovered':False,'floor':value['floor']}
        self._admit({**value,'job':None})
        live=self.inspect()['identity'];other=self.inspect(self.parent/job['slot'])['identity']
        if (live,other)==(job['after'],job['before']):exchange(self.parent,self.library.name,job['slot'])
        elif (live,other)!=(job['before'],job['after']):raise RuntimeStoreError('Interrupted runtime tree identities differ; preserved for inspection')
        self._set_system_launcher(job,SYSTEM_LF if job['action']=='rollback' else SYSTEM_CRLF)
        if self.inspect(physical=True)['identity']!=job['before']:raise RuntimeStoreError('Runtime recovery validation failed')
        if job['action']=='install':
            snapshot={'slot':job['slot'],'identity':job['after'],'status':'aborted'}
            if job.get(EOL_FLAG):snapshot[EOL_FLAG]=True
            value['snapshots'].append(snapshot)
        value['job']=None;self.save(value)
        return {'recovered':True,'floor':value['floor']}

    def rollback(self,*,guard,health,hook=lambda _:None):
        with self.lock(),guard():
            value=self.state();self._admit(value);previous=value['rollback']
            if previous is None:raise RuntimeStoreError('No runtime rollback snapshot is available')
            slot=previous['slot']
            if self.inspect()['identity']!=previous['after'] or self.inspect(self.parent/slot)['identity']!=previous['before']:raise RuntimeStoreError('Runtime rollback tree identities differ')
            value['job']={'slot':slot,'before':previous['after'],'after':previous['before'],'action':'rollback'}
            if previous.get(EOL_FLAG):value['job'][EOL_FLAG]=True
            self.save(value);hook('prepared')
            exchange(self.parent,self.library.name,slot);hook('exchanged')
            self._set_system_launcher(value['job'],SYSTEM_CRLF,hook)
            if self.inspect(physical=True)['identity']!=previous['before'] or health('active',self.library) is not True:raise RuntimeStoreError('Restored runtime validation failed')
            hook('validated')
            for item in value['snapshots']:
                if item['slot']==slot:item.update(identity=previous['after'],status='retired')
            value['rollback']=None;value['job']=None;self.save(value);hook('committed')
            return {'rolled_back':True,'floor':value['floor'],'library_sha256':previous['before']}