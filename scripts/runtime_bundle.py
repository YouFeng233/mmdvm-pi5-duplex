"""Dedicated signed frozen-runtime packages. Verification only; no live writes."""
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import zipfile

PRODUCT='mmdvm-pi5-duplex'
KIND='frozen-runtime'
MODULES=('system_updates.py','native_update.py','device_profile.py','maintenance.py','update_bundle.py','app_transaction.py','config_snapshot.py','update_worker.py','__init__.py')
LIBRARY='usr/lib/dmr-updater/'
PATHS=frozenset([*(LIBRARY+'dmr_dashboard/'+n for n in MODULES),LIBRARY+'entry.py',LIBRARY+'system-entry.py','usr/local/sbin/dmr-app-update','usr/local/sbin/dmr-system-update'])
LAUNCHERS=frozenset(('usr/local/sbin/dmr-app-update','usr/local/sbin/dmr-system-update'))
MAX_FILE=1024*1024
MAX_TOTAL=4*1024*1024
FIELDS={'schema','product','kind','architecture','version','sequence','key_id','targets','recording_maintenance_schema','files'}
SPKI=bytes.fromhex('302a300506032b6570032100')

class RuntimeBundleError(ValueError):pass

def digest(data):return hashlib.sha256(data).hexdigest()
def integer(value):return type(value) is int and 0<=value<2**63

def strict_json(raw):
    def pairs(items):
        value={}
        for key,item in items:
            if key in value:raise RuntimeBundleError('Duplicate package field')
            value[key]=item
        return value
    def invalid(_):raise RuntimeBundleError('Non-finite package number')
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=invalid)

def regular(path,limit,*,trusted=False,secret=False):
    fd=os.open(path,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 0<=info.st_size<=limit:raise RuntimeBundleError('Invalid package input file')
        if trusted and (info.st_uid!=os.geteuid() or info.st_mode&0o022):raise RuntimeBundleError('Untrusted package input')
        if secret and info.st_mode&0o077:raise RuntimeBundleError('Private signing key permissions are too broad')
        with os.fdopen(fd,'rb',closefd=False) as stream:data=stream.read(limit+1)
        after=os.fstat(fd)
        if len(data)>limit or (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):raise RuntimeBundleError('Package input changed')
        return data
    finally:os.close(fd)

def public_id(data):
    if len(data)!=44 or not data.startswith(SPKI):raise RuntimeBundleError('Ed25519 public SPKI required')
    return digest(data)

def openssl(args):
    result=subprocess.run(['/usr/bin/openssl',*args],capture_output=True,timeout=10,env={'PATH':'/usr/bin:/bin','LANG':'C'})
    if result.returncode:raise RuntimeBundleError('Runtime signature operation failed')

def manifest(raw,key_id,floor):
    value=strict_json(raw)
    if not isinstance(value,dict) or set(value)!=FIELDS:raise RuntimeBundleError('Invalid runtime manifest fields')
    if type(value['schema']) is not int or value['schema']!=1 or value['product']!=PRODUCT or value['kind']!=KIND or value['architecture']!='arm64':raise RuntimeBundleError('Unsupported runtime package')
    if value['key_id']!=key_id or not integer(floor) or not integer(value['sequence']) or value['sequence']<=floor:raise RuntimeBundleError('Runtime key or sequence is invalid')
    if not isinstance(value['version'],str) or len(value['version'])>64 or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*)?',value['version']):raise RuntimeBundleError('Invalid runtime version')
    if type(value['recording_maintenance_schema']) is not int or value['recording_maintenance_schema']!=1:raise RuntimeBundleError('Unsupported recording maintenance schema')
    targets=value['targets']
    if not isinstance(targets,list) or not 1<=len(targets)<=16:raise RuntimeBundleError('Invalid runtime targets')
    for target in targets:
        if not isinstance(target,dict) or set(target)!={'compatible','architecture','os_id','os_major'} or any(not isinstance(v,str) or not re.fullmatch('[a-z0-9,+_.-]{1,100}',v) for v in target.values()):raise RuntimeBundleError('Invalid runtime target')
        if target['architecture']!='arm64' or not target['os_major'].isdecimal():raise RuntimeBundleError('Unsupported runtime target architecture')
    files=value['files']
    if not isinstance(files,dict) or set(files)!=PATHS:raise RuntimeBundleError('Runtime payload must contain exactly the fixed 13 files')
    total=0
    for name,entry in files.items():
        if not isinstance(entry,dict) or set(entry)!={'bytes','sha256','mode'}:raise RuntimeBundleError('Invalid runtime file description')
        if not integer(entry['bytes']) or not 0<entry['bytes']<=MAX_FILE or not isinstance(entry['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',entry['sha256']):raise RuntimeBundleError('Invalid runtime file digest or size')
        if type(entry['mode']) is not int or entry['mode']!=(0o755 if name in LAUNCHERS else 0o644):raise RuntimeBundleError('Invalid runtime file mode')
        total+=entry['bytes']
    if total>MAX_TOTAL:raise RuntimeBundleError('Runtime payload exceeds limit')
    return value

@dataclass(frozen=True)
class VerifiedRuntime:
    manifest:dict
    payload:dict
    archive_sha256:str

def verify(package,public_key,floor=0):
    raw=regular(package,MAX_TOTAL+65536);key=regular(public_key,4096,trusted=True);key_id=public_id(key)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos=archive.infolist();names=[x.filename for x in infos]
            expected={'manifest.json','manifest.sig',*('payload/'+name for name in PATHS)}
            if len(names)!=len(expected) or set(names)!=expected:raise RuntimeBundleError('Unexpected or duplicate runtime archive entry')
            for info in infos:
                limit=64 if info.filename=='manifest.sig' else 65536 if info.filename=='manifest.json' else MAX_FILE
                if info.is_dir() or info.flag_bits&1 or info.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) or info.file_size>limit or stat.S_IFMT(info.external_attr>>16)!=stat.S_IFREG:raise RuntimeBundleError('Invalid runtime archive member')
            metadata=archive.read('manifest.json');signature=archive.read('manifest.sig')
            if len(signature)!=64:raise RuntimeBundleError('Invalid runtime signature size')
            value=manifest(metadata,key_id,floor)
            with tempfile.TemporaryDirectory(prefix='dmr-runtime-verify-') as directory:
                work=Path(directory);(work/'public.der').write_bytes(key);(work/'manifest.json').write_bytes(metadata);(work/'signature').write_bytes(signature)
                openssl(['pkeyutl','-verify','-rawin','-pubin','-keyform','DER','-inkey',str(work/'public.der'),'-in',str(work/'manifest.json'),'-sigfile',str(work/'signature')])
            payload={}
            for name,entry in value['files'].items():
                data=archive.read('payload/'+name)
                if len(data)!=entry['bytes'] or digest(data)!=entry['sha256']:raise RuntimeBundleError('Runtime payload digest differs')
                if name.endswith('.py'):
                    try:compile(data,name,'exec')
                    except (SyntaxError,ValueError):raise RuntimeBundleError('Runtime Python syntax is incompatible') from None
                payload[name]=data
    except (zipfile.BadZipFile,KeyError,UnicodeError,RuntimeError) as error:
        raise RuntimeBundleError('Invalid runtime archive') from error
    return VerifiedRuntime(value,payload,digest(raw))

def build(factory_root,private_key,output,version,sequence,targets):
    root=Path(factory_root);output=Path(output)
    meta=strict_json(regular(root/(LIBRARY+'runtime.json'),131072))
    if not isinstance(meta,dict) or type(meta.get('schema')) is not int or meta['schema']!=1 or not isinstance(meta.get('files_sha256'),dict) or meta.get('application_self_update') is not False or type(meta.get('recording_maintenance_schema')) is not int or meta['recording_maintenance_schema']!=1 or set(meta.get('files_sha256',{}))!=PATHS:raise RuntimeBundleError('Complete current factory runtime required')
    payload={};files={}
    for name in sorted(PATHS):
        data=regular(root/name,MAX_FILE)
        if digest(data)!=meta['files_sha256'][name]:raise RuntimeBundleError('Factory runtime integrity differs')
        payload[name]=data;files[name]={'bytes':len(data),'sha256':digest(data),'mode':0o755 if name in LAUNCHERS else 0o644}
    secret=regular(private_key,16384,trusted=True,secret=True)
    with tempfile.TemporaryDirectory(prefix='dmr-runtime-sign-') as directory:
        work=Path(directory);key=work/'private.pem';key.write_bytes(secret);key.chmod(0o600)
        public=work/'public.der';openssl(['pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public)])
        value={'schema':1,'product':PRODUCT,'kind':KIND,'architecture':'arm64','version':version,'sequence':sequence,'key_id':public_id(public.read_bytes()),'targets':targets,'recording_maintenance_schema':1,'files':files}
        metadata=json.dumps(value,sort_keys=True,separators=(',',':')).encode()+b'\n';manifest(metadata,value['key_id'],0)
        (work/'manifest.json').write_bytes(metadata);openssl(['pkeyutl','-sign','-rawin','-inkey',str(key),'-in',str(work/'manifest.json'),'-out',str(work/'signature')])
        with output.open('xb') as f:
            try:
                with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED) as archive:
                    for name,data in [('manifest.json',metadata),('manifest.sig',(work/'signature').read_bytes()),*[('payload/'+name,payload[name]) for name in sorted(payload)]]:
                        info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.create_system=3;info.external_attr=(stat.S_IFREG|0o644)<<16;info.compress_type=zipfile.ZIP_DEFLATED;archive.writestr(info,data)
                f.flush();os.fsync(f.fileno())
            except BaseException:output.unlink(missing_ok=True);raise
        try:verified=verify(output,public)
        except BaseException:output.unlink(missing_ok=True);raise
    return {'kind':KIND,'version':version,'sequence':sequence,'files':len(payload),'archive_sha256':verified.archive_sha256,'signed':True,'installed':False}