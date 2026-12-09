#!/usr/bin/env python3
"""Windows CurrentUser-DPAPI release identity; plaintext key only in RAM/tmpfs."""
import argparse
import base64
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

PRODUCT='mmdvm-pi5-duplex'
MAGIC=b'DMR-RELEASE-DPAPI-1\n'
ENTROPY=b'DMR Desk release signing identity v1'
PROJECT=Path(__file__).resolve().parents[1]
IMAGE='sha256:582e7a14f1d7b6c540f4d7ec679c19f4600c989361666c0ee6368473ccd257bc'


def dpapi(raw,protect):
    if os.name!='nt':raise RuntimeError('Windows CurrentUser DPAPI is required')
    if not isinstance(raw,bytes) or not raw or len(raw)>65536:raise ValueError('Invalid protected identity size')
    class Blob(ctypes.Structure):_fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]
    crypt=ctypes.WinDLL('crypt32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    buffer=ctypes.create_string_buffer(raw);entropy=ctypes.create_string_buffer(ENTROPY)
    source=Blob(len(raw),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)));extra=Blob(len(ENTROPY),ctypes.cast(entropy,ctypes.POINTER(ctypes.c_ubyte)));result=Blob()
    function=crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    function.argtypes=[ctypes.POINTER(Blob),wintypes.LPCWSTR if protect else ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    function.restype=wintypes.BOOL
    try:
        # UI_FORBIDDEN only; deliberately never LOCAL_MACHINE.
        ok=function(ctypes.byref(source),'DMR Desk release identity' if protect else None,ctypes.byref(extra),None,None,1,ctypes.byref(result))
        if not ok:raise RuntimeError('Windows release identity protection failed')
        return ctypes.string_at(result.pbData,result.cbData)
    finally:
        ctypes.memset(buffer,0,len(buffer))
        if result.pbData:
            ctypes.memset(result.pbData,0,result.cbData);kernel.LocalFree(ctypes.cast(result.pbData,ctypes.c_void_p))


def outside_repo(path):
    path=Path(path).absolute()
    if path.resolve().is_relative_to(PROJECT):raise ValueError('Private identity must stay outside the repository')
    for part in (path,*path.parents):
        if part.is_symlink() or (hasattr(part,'is_junction') and part.is_junction()):raise ValueError('Linked identity paths are refused')
    if path.exists() and (not path.is_file() or path.stat().st_nlink!=1 or path.stat().st_size>65536):raise ValueError('Invalid encrypted identity file')
    return path


@contextmanager
def identity_lock(path):
    if os.name!='nt':raise RuntimeError('Windows release operator required')
    import msvcrt
    path=outside_repo(path);path.parent.mkdir(parents=True,exist_ok=True)
    lock=outside_repo(path.with_name(path.name+'.lock'))
    with lock.open('a+b') as handle:
        if handle.seek(0,2)==0:handle.write(b'\0');handle.flush()
        handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        try:yield path
        finally:handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)


def public_data(value):
    if not isinstance(value,dict) or set(value)!={'schema','product','public_der','private_pem','next_sequence'} or type(value['schema']) is not int or value['schema']!=1 or value['product']!=PRODUCT or not isinstance(value['public_der'],str) or not isinstance(value['private_pem'],str) or type(value['next_sequence']) is not int or not 1<=value['next_sequence']<2**63:raise ValueError('Invalid encrypted identity payload')
    public=base64.b64decode(value['public_der'],validate=True);private=base64.b64decode(value['private_pem'],validate=True)
    if len(public)!=44 or not public.startswith(bytes.fromhex('302a300506032b6570032100')) or not private.startswith(b'-----BEGIN PRIVATE KEY-----') or len(private)>4096:raise ValueError('Invalid encrypted release key')
    return public,hashlib.sha256(public).hexdigest()


def read_identity(path):
    raw=outside_repo(path).read_bytes()
    if not raw.startswith(MAGIC):raise ValueError('Not a protected release identity')
    value=json.loads(dpapi(raw[len(MAGIC):],False));public_data(value);return value


def write_identity(path,value,create=False):
    public_data(value);raw=MAGIC+dpapi(json.dumps(value,sort_keys=True).encode(),True)
    if dpapi(raw[len(MAGIC):],False)!=json.dumps(value,sort_keys=True).encode():raise ValueError('Identity encryption roundtrip failed')
    if create:
        with path.open('xb') as target:target.write(raw);target.flush();os.fsync(target.fileno())
    else:
        fd,name=tempfile.mkstemp(prefix='.release-identity-',dir=path.parent)
        try:
            with os.fdopen(fd,'wb') as target:target.write(raw);target.flush();os.fsync(target.fileno())
            os.replace(name,path)
        finally:
            if os.path.exists(name):os.unlink(name)


def container(code,payload=None,mounts=()):
    args=['docker','run','--rm','--log-driver','none','--pull=never','--network','none','--read-only','--user','0:0','--cap-drop','ALL','--security-opt','no-new-privileges','--ulimit','core=0:0','--memory','1g','--memory-swap','1g',
          '--tmpfs','/run/signing:rw,noexec,nosuid,nodev,size=1m,mode=0700','--tmpfs','/tmp:rw,noexec,nosuid,nodev,size=16m']
    for source,destination,readonly in mounts:
        args.extend(['--mount','type=bind,src='+str(Path(source).resolve())+',dst='+destination+(',readonly' if readonly else '')])
    args.extend(['-i','-e','PYTHONDONTWRITEBYTECODE=1',IMAGE,'python3','-B','-c',code])
    result=subprocess.run(args,input=json.dumps(payload or {}).encode(),capture_output=True,timeout=120)
    if result.returncode:raise RuntimeError('Offline release container failed; no key output is logged')
    if len(result.stdout)>65536:raise RuntimeError('Release container output exceeds limit')
    return json.loads(result.stdout)


GENERATE="""import base64,json,subprocess
from pathlib import Path
key=Path('/run/signing/key.pem');public=Path('/run/signing/public.der')
subprocess.run(['/usr/bin/openssl','genpkey','-algorithm','ED25519','-out',str(key)],check=True,capture_output=True)
key.chmod(0o600)
subprocess.run(['/usr/bin/openssl','pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public)],check=True,capture_output=True)
print(json.dumps({'public_der':base64.b64encode(public.read_bytes()).decode(),'private_pem':base64.b64encode(key.read_bytes()).decode()}))
"""

SIGN=r"""import base64,hashlib,json,sys
from pathlib import Path
sys.path.insert(0,'/project/dashboard')
from dmr_dashboard import update_bundle as bundle,release_index as index
value=json.load(sys.stdin);key=Path('/run/signing/key.pem');key.write_bytes(base64.b64decode(value['private_pem'],validate=True));key.chmod(0o600)
public=Path('/run/signing/public.der');bundle._openssl(['pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public)])
if hashlib.sha256(public.read_bytes()).hexdigest()!=value['key_id']:raise ValueError('Release identity mismatch')
try:
 built=bundle.build_bundle('/application',key,Path('/output/application.zip'),value['version'],value['sequence'],core_directory='/core' if value.get('core_directory') else None,targets=value.get('targets'))
 pointer=index.build_index(Path('/output/application.zip'),key,Path('/output/index.json'),value['bundle_url'],value['channel'],validity_days=value['validity_days'])
 verified=bundle.verify_bundle(Path('/output/application.zip'),public,0)
 index.verify_index(Path('/output/index.json').read_bytes(),public.read_bytes(),value['channel'])
 Path('/output/release-ed25519.der').write_bytes(public.read_bytes())
 result={'schema':1,'bundle':built,'index':pointer,'bundle_verified':True,'index_verified':True,'archive_sha256':verified.archive_sha256}
 Path('/output/release.json').write_text(json.dumps(result,sort_keys=True)+'\n')
 print(json.dumps(result))
finally:key.unlink(missing_ok=True)
"""


RENEW=r"""import base64,hashlib,json,sys
from pathlib import Path
sys.path.insert(0,'/project/dashboard')
from dmr_dashboard import update_bundle as bundle,release_index as index
value=json.load(sys.stdin);key=Path('/run/signing/key.pem');key.write_bytes(base64.b64decode(value['private_pem'],validate=True));key.chmod(0o600)
public=Path('/run/signing/public.der');bundle._openssl(['pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public)])
if hashlib.sha256(public.read_bytes()).hexdigest()!=value['key_id']:raise ValueError('Release identity mismatch')
try:
 verified=bundle.verify_bundle(Path('/package/application.zip'),public,0)
 if verified.manifest['sequence']>=value['next_sequence']:raise ValueError('Release sequence was not reserved by this identity')
 pointer=index.build_index(Path('/package/application.zip'),key,Path('/output/index.json'),value['bundle_url'],value['channel'],validity_days=value['validity_days'])
 index.verify_index(Path('/output/index.json').read_bytes(),public.read_bytes(),value['channel'])
 result={'schema':1,'index':pointer,'index_verified':True,'archive_sha256':verified.archive_sha256,'bundle_unchanged':True}
 Path('/output/release.json').write_text(json.dumps(result,sort_keys=True)+'\n')
 print(json.dumps(result))
finally:key.unlink(missing_ok=True)
"""


def export_public(path,public):
    path=Path(path)
    if path.exists():
        if path.is_symlink() or not path.is_file() or path.read_bytes()!=public:raise ValueError('Refusing to replace a public identity')
        return
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as target:target.write(public);target.flush();os.fsync(target.fileno())


def initialize(key_file,public_key):
    key_file=outside_repo(key_file)
    if key_file.exists() or Path(public_key).exists():raise FileExistsError('Identity initialization never overwrites files')
    with identity_lock(key_file):
        generated=container(GENERATE)
        value={'schema':1,'product':PRODUCT,**generated,'next_sequence':1};public,key_id=public_data(value)
        write_identity(key_file,value,create=True);export_public(public_key,public)
    return {'key_id':key_id,'next_sequence':1,'encrypted':True,'scope':'Windows CurrentUser','private_key_published':False}


def info(key_file,public_key=None):
    with identity_lock(key_file):value=read_identity(key_file)
    public,key_id=public_data(value)
    if public_key:export_public(public_key,public)
    return {'key_id':key_id,'next_sequence':value['next_sequence'],'encrypted':True,'scope':'Windows CurrentUser'}


def sign(key_file,application,output,version,sequence,bundle_url,channel,validity_days=30,core_directory=None,targets=None):
    if type(sequence) is not int or not 1<=sequence<2**63-1:raise ValueError('Invalid release sequence')
    application=Path(application).resolve();output=Path(output).absolute()
    if not application.is_dir() or output.exists() or output.resolve().is_relative_to(application):raise ValueError('Release output must be new and outside the application source')
    # Reserve before signing; a failed build consumes the sequence. This is a
    # local-process safeguard, not protection against restored old disk backups.
    with identity_lock(key_file):
        value=read_identity(key_file);public,key_id=public_data(value)
        if sequence<value['next_sequence']:raise ValueError('Release sequence has already been consumed')
        value['next_sequence']=sequence+1;write_identity(outside_repo(key_file),value)
    output.mkdir(parents=True)
    payload={'private_pem':value['private_pem'],'key_id':key_id,'version':version,'sequence':sequence,'bundle_url':bundle_url,'channel':channel,'validity_days':validity_days}
    payload.update(core_directory=core_directory is not None,targets=targets)
    mounts=((PROJECT,'/project',True),(application,'/application',True),(output,'/output',False))
    if core_directory is not None:mounts+=((Path(core_directory).resolve(),'/core',True),)
    return container(SIGN,payload,mounts)


def renew_index(key_file,bundle,output,bundle_url,channel,validity_days=30):
    package=Path(bundle).resolve();output=Path(output).absolute()
    if not package.is_file() or output.exists():raise ValueError('Index input must exist and output must be new')
    with identity_lock(key_file):value=read_identity(key_file)
    public,key_id=public_data(value);output.mkdir(parents=True)
    payload={'private_pem':value['private_pem'],'key_id':key_id,'next_sequence':value['next_sequence'],'bundle_url':bundle_url,'channel':channel,'validity_days':validity_days}
    return container(RENEW,payload,((PROJECT,'/project',True),(package,'/package/application.zip',True),(output,'/output',False)))


def main():
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    for name in ('init','info','public','sign','index'):
        sub=commands.add_parser(name);sub.add_argument('--key-file',type=Path,required=True)
        if name in ('init','public'):sub.add_argument('--public-key',type=Path,required=True)
        if name=='index':
            sub.add_argument('--bundle',type=Path,required=True)
        if name in ('sign','index'):
            sub.add_argument('--output',type=Path,required=True);sub.add_argument('--bundle-url',required=True);sub.add_argument('--channel',choices=('stable','preview'),required=True);sub.add_argument('--validity-days',type=int,default=30)
        if name=='sign':
            sub.add_argument('--application',type=Path,required=True)
            sub.add_argument('--version',required=True);sub.add_argument('--sequence',type=int,required=True);sub.add_argument('--core-directory',type=Path);sub.add_argument('--targets',type=Path)
    args=parser.parse_args()
    if args.command=='init':result=initialize(args.key_file,args.public_key)
    elif args.command in ('info','public'):result=info(args.key_file,getattr(args,'public_key',None))
    elif args.command=='index':result=renew_index(args.key_file,args.bundle,args.output,args.bundle_url,args.channel,args.validity_days)
    else:result=sign(args.key_file,args.application,args.output,args.version,args.sequence,args.bundle_url,args.channel,args.validity_days,core_directory=args.core_directory,targets=json.loads(args.targets.read_text()) if args.targets else None)
    print(json.dumps(result))

if __name__=='__main__':
    try:main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:raise SystemExit('Release operation failed: '+type(error).__name__) from None
