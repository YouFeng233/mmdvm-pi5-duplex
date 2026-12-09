"""Signed application bundles: verify and stage only; never install or restart."""
from dataclasses import dataclass, field
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import ssl
import stat
import struct
import subprocess
import tempfile
import time
import uuid
import zipfile
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

PRODUCT = 'mmdvm-pi5-duplex'
SCHEMA = 2
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_FILES = 4096
REQUIRED = {'dmr_dashboard/__init__.py', 'dmr_dashboard/server.py', 'dmr_dashboard/control.py'}
ED25519_SPKI_PREFIX = bytes.fromhex('302a300506032b6570032100')
RESERVED = {'settings.json','host.ini','gateway.ini','oled.json','fan.json','wificountry.json','privacy.json','token','tailscaled.state','shadow','passwd','authorized_keys','snapshot.tar.gz'}
FIELDS = {'schema','product','architecture','kind','version','sequence','key_id','minimum_updater_schema','files'}


class BundleError(ValueError):
    pass


def _integer(value):
    return type(value) is int and 0 <= value < 2**63


def _version(value):
    return isinstance(value,str) and len(value)<=64 and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*)?',value) is not None


def _read_regular(path, limit, trusted=False, secret=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise BundleError('Expected a bounded regular file')
        if trusted and (info.st_uid != os.geteuid() or info.st_nlink != 1 or info.st_mode & 0o022):
            raise BundleError('Untrusted local trust configuration')
        if secret and info.st_mode & 0o077:
            raise BundleError('Signing key must be private')
        with os.fdopen(fd, 'rb', closefd=False) as source:
            data = source.read(limit + 1)
        after = os.fstat(fd)
        if len(data) > limit or (info.st_size,info.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
            raise BundleError('Input changed or exceeds limit')
        return data
    finally:
        os.close(fd)


def _json(data):
    def pairs(items):
        result = {}
        for key,value in items:
            if key in result:raise BundleError('Duplicate manifest key')
            result[key] = value
        return result
    try:
        return json.loads(data,object_pairs_hook=pairs)
    except (UnicodeError,ValueError) as error:
        raise BundleError('Invalid JSON metadata') from error


def _public_key(data):
    if len(data) != 44 or not data.startswith(ED25519_SPKI_PREFIX):
        raise BundleError('Only an Ed25519 SPKI DER public key is supported')
    return hashlib.sha256(data).hexdigest()


def _path(name):
    if not isinstance(name,str) or len(name)>200 or not re.fullmatch(r'[A-Za-z0-9_./@+\-]+',name):
        raise BundleError('Invalid bundle path')
    path = PurePosixPath(name)
    if path.is_absolute() or str(path)!=name or len(path.parts)<2 or path.parts[0]!='dmr_dashboard':
        raise BundleError('Bundle is outside the application tree')
    if any(part.startswith('.') or part=='__pycache__' for part in path.parts):
        raise BundleError('Hidden, traversal or cache entry refused')
    if path.name.lower() in RESERVED or path.suffix.lower() in ('.pyc','.sqlite','.sqlite3','.db','.key','.pem','.der'):
        raise BundleError('Configuration, identity or generated data refused')
    return name


def _manifest(data,key_id,minimum_sequence):
    value = _json(data)
    if not isinstance(value,dict) or set(value)!=FIELDS:
        raise BundleError('Unsupported manifest fields')
    if type(value['schema']) is not int or value['schema'] not in (1,2) or value['product']!=PRODUCT or value['architecture']!='arm64' or value['kind']!='application':
        raise BundleError('Wrong bundle schema, product, architecture or kind')
    if not _integer(value['minimum_updater_schema']) or value['minimum_updater_schema']>SCHEMA:
        raise BundleError('A newer updater is required')
    if not _integer(minimum_sequence) or not _integer(value['sequence']) or value['sequence']<=minimum_sequence:
        raise BundleError('Bundle sequence is stale or invalid')
    if value['key_id']!=key_id:
        raise BundleError('Signing key identity differs')
    version=value['version']
    if not _version(version):
        raise BundleError('Invalid release version')
    files=value['files']
    if not isinstance(files,dict) or not REQUIRED<=set(files) or not 1<=len(files)<=MAX_FILES:
        raise BundleError('Incomplete or oversized application manifest')
    total=0
    for name,entry in files.items():
        _path(name)
        if not isinstance(entry,dict) or set(entry)!={'bytes','sha256'} or not _integer(entry['bytes']) or entry['bytes']>MAX_FILE or not isinstance(entry['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',entry['sha256']):
            raise BundleError('Invalid file metadata')
        total+=entry['bytes']
    if total>MAX_TOTAL:raise BundleError('Bundle expansion exceeds limit')
    return value


def _openssl(args):
    try:
        result=subprocess.run(['/usr/bin/openssl',*args],input=b'',capture_output=True,timeout=10)
    except (OSError,subprocess.SubprocessError) as error:
        raise BundleError('Signature operation unavailable') from error
    if result.returncode:
        raise BundleError('Signature operation failed')


@dataclass(frozen=True)
class VerifiedBundle:
    manifest: dict
    archive_sha256: str
    _archive: bytes = field(repr=False)
    profile: dict = field(default=None,repr=False)


def _archive_boundary(raw):
    # V1 does not use ZIP64, split volumes, comments or trailing bytes. Bound the
    # central directory before ZipFile eagerly allocates one object per entry.
    if len(raw)<22 or raw[:4]!=b'PK\x03\x04' or raw[-22:-18]!=b'PK\x05\x06':
        raise BundleError('Unsupported archive envelope')
    disk,central_disk,on_disk,total,size,offset,comment=struct.unpack_from('<4H2IH',raw,len(raw)-18)
    if disk or central_disk or on_disk!=total or not 2<=total<=MAX_FILES+2 or comment or size>2*1024*1024 or offset+size!=len(raw)-22:
        raise BundleError('Archive directory exceeds limits')
    return total


def _sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def verify_bundle(bundle,public_key,minimum_sequence=0):
    raw=_read_regular(bundle,MAX_ARCHIVE)
    key=_read_regular(public_key,4096,trusted=True);key_id=_public_key(key)
    expected_count=_archive_boundary(raw)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members=archive.infolist()
            if len(members)!=expected_count or len({m.filename for m in members})!=len(members):
                raise BundleError('Duplicate or excessive archive entries')
            for item in members:
                kind=stat.S_IFMT(item.external_attr>>16)
                if len(item.filename)>220 or item.is_dir() or kind not in (0,stat.S_IFREG) or item.flag_bits&1 or item.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) or item.file_size>MAX_FILE:
                    raise BundleError('Unsupported archive entry')
            if archive.getinfo('manifest.json').file_size>1024*1024 or archive.getinfo('manifest.sig').file_size!=64:
                raise BundleError('Invalid signature metadata size')
            metadata=archive.read('manifest.json');signature=archive.read('manifest.sig')
            with tempfile.TemporaryDirectory(prefix='dmr-signature-') as directory:
                work=Path(directory);(work/'public.der').write_bytes(key);(work/'manifest.json').write_bytes(metadata);(work/'manifest.sig').write_bytes(signature)
                _openssl(['pkeyutl','-verify','-pubin','-keyform','DER','-inkey',str(work/'public.der'),'-rawin','-in',str(work/'manifest.json'),'-sigfile',str(work/'manifest.sig')])
            manifest=_manifest(metadata,key_id,minimum_sequence)
            if {m.filename for m in members}!={'manifest.json','manifest.sig',*('payload/'+name for name in manifest['files'])}:
                raise BundleError('Archive and signed manifest differ')
            for name,entry in manifest['files'].items():
                item=archive.getinfo('payload/'+name)
                if item.file_size!=entry['bytes']:raise BundleError('Signed file size differs')
                with archive.open(item) as stream:content=stream.read(MAX_FILE+1)
                if len(content)!=entry['bytes'] or hashlib.sha256(content).hexdigest()!=entry['sha256']:
                    raise BundleError('Signed file digest differs')
                if name=='dmr_dashboard/__init__.py':
                    text=content.decode('utf-8')
                    match=re.search(r'^__version__\s*=\s*"([^"\n]+)"',text,re.M)
                    if not match or match[1]!=manifest['version']:raise BundleError('Application version differs from signed manifest')
    except (zipfile.BadZipFile,KeyError,UnicodeError,RuntimeError) as error:
        raise BundleError('Invalid application archive') from error
    profile=None
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        profile_name='dmr_dashboard/software.json'
        if profile_name in manifest['files']:
            from .device_profile import validate_profile,NATIVE
            profile=validate_profile(_json(archive.read('payload/'+profile_name)),manifest['version'])
            if manifest['minimum_updater_schema']<2:raise BundleError('Hardware-aware updater required')
            expected={'dmr_dashboard/native/'+name for name in profile['components']}
            actual={name for name in manifest['files'] if name.startswith('dmr_dashboard/native/')}
            if actual!=expected:raise BundleError('Signed core profile and payload differ')
            for name,entry in profile['components'].items():
                path='dmr_dashboard/native/'+name
                if manifest['files'][path]['sha256']!=entry['sha256']:raise BundleError('Core digest differs from component profile')
                header=archive.read('payload/'+path)[:64]
                if (len(header)<64 or header[:7]!=b'\x7fELF\x02\x01\x01' or struct.unpack_from('<H',header,18)[0]!=183
                    or struct.unpack_from('<H',header,16)[0] not in (2,3)):raise BundleError('Core is not an ARM64 ELF executable')
        elif manifest['schema']>=2 or any(n.startswith('dmr_dashboard/native/') for n in manifest['files']):
            raise BundleError('Signed hardware/software profile required')
    return VerifiedBundle(manifest,hashlib.sha256(raw).hexdigest(),raw,profile)


def _under(root,name):
    path=root
    for part in Path(name).parts:
        path=path/part
        if path.is_symlink():raise BundleError('Symlink in update storage or trust path')
        if path.exists() and path.is_dir():
            info=path.stat()
            if info.st_uid!=os.geteuid() or info.st_mode&0o022:raise BundleError('Writable or foreign update directory')
    return path


def _device_root(root):
    root=Path(root).resolve()
    if not (root/'etc/dmr-headless-image').is_file():raise BundleError('Not a DMR Desk image')
    if root==Path('/') and platform.machine() not in ('aarch64','arm64'):raise BundleError('ARM64 required')
    return root


def _load_trust(root):
    key=_under(root,'etc/dmr-updates/release-ed25519.der')
    key_id=_public_key(_read_regular(key,4096,trusted=True))
    bootstrap=_json(_read_regular(_under(root,'etc/dmr-updates/bootstrap.json'),65536,trusted=True))
    if not isinstance(bootstrap,dict) or set(bootstrap)!={'schema','product','key_id','minimum_sequence'} or type(bootstrap['schema']) is not int or bootstrap['schema']!=1 or bootstrap['product']!=PRODUCT or bootstrap['key_id']!=key_id or not _integer(bootstrap['minimum_sequence']):
        raise BundleError('Invalid trust bootstrap')
    floor=bootstrap['minimum_sequence']
    state_path=_under(root,'var/lib/dmr-updates/state.json')
    if state_path.exists():
        state=_json(_read_regular(state_path,65536,trusted=True))
        if not isinstance(state,dict) or set(state)!={'schema','highest_sequence'} or type(state['schema']) is not int or state['schema']!=1 or not _integer(state['highest_sequence']):raise BundleError('Invalid persistent update state')
        floor=max(floor,state['highest_sequence'])
    return key,key_id,floor


def stage_bundle(bundle,root=Path('/')):
    root=_device_root(root)
    key,key_id,floor=_load_trust(root)
    verified=verify_bundle(bundle,key,floor)
    if verified.manifest['key_id']!=key_id:raise BundleError('Trust key changed during verification')
    from .device_profile import require_compatible
    require_compatible(verified.profile,root)
    base=_under(root,'var/lib/dmr-updates/staging');base.mkdir(parents=True,exist_ok=True,mode=0o700)
    if stat.S_IMODE(base.stat().st_mode)!=0o700 or base.stat().st_uid!=os.geteuid():raise BundleError('Update storage must be private')
    identifier=uuid.uuid4().hex;temporary=base/('.creating-'+identifier);complete=base/identifier;temporary.mkdir(mode=0o700)
    try:
        original=temporary/'.archive.zip'
        fd=os.open(original,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as output:
            output.write(verified._archive);output.flush();os.fsync(output.fileno())
        with zipfile.ZipFile(io.BytesIO(verified._archive)) as archive:
            for name in verified.manifest['files']:
                path=temporary/'payload'/name;path.parent.mkdir(parents=True,exist_ok=True)
                directory=path.parent
                while directory!=temporary:
                    directory.chmod(0o755);directory=directory.parent
                with path.open('xb') as target:
                    with archive.open('payload/'+name) as source:shutil.copyfileobj(source,target,65536)
                    os.fchmod(target.fileno(),0o644);target.flush();os.fsync(target.fileno())
            for name in ('manifest.json','manifest.sig'):
                path=temporary/name
                with path.open('xb') as target:
                    target.write(archive.read(name));os.fchmod(target.fileno(),0o600);target.flush();os.fsync(target.fileno())
        for directory in sorted((p for p in temporary.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):_sync_directory(directory)
        _sync_directory(temporary)
        temporary.rename(complete)
        _sync_directory(base)
        return {'ok':True,'staged_id':identifier,'version':verified.manifest['version'],'sequence':verified.manifest['sequence'],'archive_sha256':verified.archive_sha256,'files':len(verified.manifest['files']),'installed':False,'services_restarted':False,'configuration_modified':False}
    except BaseException:
        if temporary.exists() and not temporary.is_symlink() and temporary.parent.resolve()==base.resolve():shutil.rmtree(temporary)
        raise


def _https_url(url):
    if not isinstance(url,str) or len(url)>8192 or any(ord(c)<=32 for c in url):raise BundleError('Invalid update URL')
    try:
        parsed=urlsplit(url)
        if parsed.scheme!='https' or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment or (parsed.port is not None and not 1<=parsed.port<=65535):
            raise BundleError('HTTPS required without embedded credentials or fragments')
    except ValueError as error:
        raise BundleError('HTTPS required without embedded credentials or fragments') from None
    return url


class _HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self,request,fp,code,message,headers,newurl):
        _https_url(newurl)
        return super().redirect_request(request,fp,code,message,headers,newurl)


def download_and_stage(url,root=Path('/'),*,allow_current=False,expected=None):
    _https_url(url)
    if expected is not None and (not isinstance(expected,dict) or set(expected)!={'version','sequence','archive_sha256'} or not _version(expected['version']) or not _integer(expected['sequence']) or expected['sequence']==0 or not isinstance(expected['archive_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',expected['archive_sha256'])):raise BundleError('Invalid expected release metadata')
    root=_device_root(root)
    _load_trust(root)  # No network request until local release trust is configured.
    cache=_under(root,'var/lib/dmr-updates/downloads');cache.mkdir(parents=True,exist_ok=True,mode=0o700)
    if stat.S_IMODE(cache.stat().st_mode)!=0o700 or cache.stat().st_uid!=os.geteuid():raise BundleError('Download storage must be private')
    opener=build_opener(_HTTPSRedirects(),HTTPSHandler(context=ssl.create_default_context()))
    with tempfile.TemporaryDirectory(prefix='.download-',dir=cache) as directory:
        target=Path(directory)/'incoming.zip';deadline=time.monotonic()+90;received=0
        try:
            with opener.open(Request(url,headers={'User-Agent':'DMR-Desk-Updater/1'}),timeout=15) as response:
                if response.status!=200:raise BundleError('Unexpected update response')
                declared=response.headers.get('Content-Length')
                if declared is not None and (not declared.isdecimal() or not 0<int(declared)<=MAX_ARCHIVE):raise BundleError('Update download exceeds limit or has invalid length')
                fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as output:
                    while True:
                        if time.monotonic()>deadline:raise BundleError('Update download deadline exceeded')
                        data=response.read(65536)
                        if not data:break
                        received+=len(data)
                        if received>MAX_ARCHIVE:raise BundleError('Update download exceeds limit')
                        output.write(data)
                    if declared is not None and received!=int(declared):raise BundleError('Update download was truncated')
                    output.flush();os.fsync(output.fileno())
        except BundleError:
            raise
        except (OSError,URLError,HTTPException,ValueError):
            raise BundleError('Update download failed') from None
        if allow_current or expected is not None:
            key,key_id,floor=_load_trust(root)
            verified=verify_bundle(target,key,0)
            _,current_key,current_floor=_load_trust(root)
            if current_key!=key_id or current_floor!=floor:raise BundleError('Release trust changed during download')
            if expected is not None and (verified.archive_sha256!=expected['archive_sha256'] or verified.manifest['version']!=expected['version'] or verified.manifest['sequence']!=expected['sequence']):raise BundleError('Downloaded bundle differs from signed index')
            if allow_current and verified.manifest['sequence']<=floor:
                return {'ok':True,'no_update':True,'version':verified.manifest['version'],'sequence':verified.manifest['sequence'],'downloaded':True,'https_only':True,'installed':False}
        result=stage_bundle(target,root)
    return {**result,'downloaded':True,'https_only':True}


def build_bundle(application,signing_key,output,version,sequence,*,core_directory=None,targets=None):
    application=Path(application).resolve();output=Path(output)
    secret=_read_regular(signing_key,16384,trusted=True,secret=True)
    files={};contents={};total=0;visited=0
    for path in application.rglob('*'):
        visited+=1
        if visited>MAX_FILES*2:raise BundleError('Too many application source entries')
        relative=path.relative_to(application)
        if '__pycache__' in relative.parts or path.suffix=='.pyc':continue
        if path.is_symlink():raise BundleError('Source symlink refused')
        if path.is_dir():continue
        if relative.as_posix()=='software.json' or relative.parts[0]=='native':continue
        name=_path('dmr_dashboard/'+relative.as_posix());data=_read_regular(path,MAX_FILE)
        total+=len(data)
        if total>MAX_TOTAL or len(files)>=MAX_FILES:raise BundleError('Application source exceeds limit')
        contents[name]=data;files[name]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    from .device_profile import DEFAULT_TARGETS,NATIVE,validate_profile
    components={}
    if core_directory is not None:
        core_directory=Path(core_directory)
        metadata=_json(_read_regular(core_directory/'build-result.json',1024*1024))
        projects=metadata.get('projects',{})
        for name in sorted(NATIVE):
            entry=next((v for v in projects.values() if v.get('binary')==name),None)
            if not entry:raise BundleError('Missing native build provenance')
            data=_read_regular(core_directory/name,MAX_FILE);digest=hashlib.sha256(data).hexdigest()
            if digest!=entry['sha256']:raise BundleError('Native build digest differs')
            path='dmr_dashboard/native/'+name;contents[path]=data;files[path]={'bytes':len(data),'sha256':digest}
            components[name]={'version':entry['version'],'sha256':digest}
    profile=validate_profile({'schema':1,'version':version,'targets':targets if targets is not None else DEFAULT_TARGETS,'components':components},version)
    data=(json.dumps(profile,sort_keys=True)+'\n').encode();name='dmr_dashboard/software.json';contents[name]=data;files[name]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    if sum(v['bytes'] for v in files.values())>MAX_TOTAL:raise BundleError('Application source exceeds limit')
    with tempfile.TemporaryDirectory(prefix='dmr-bundle-sign-') as directory:
        work=Path(directory);private=work/'private.pem';private.write_bytes(secret);private.chmod(0o600)
        public=work/'public.der'
        _openssl(['pkey','-in',str(private),'-pubout','-outform','DER','-out',str(public)])
        key_id=_public_key(public.read_bytes())
        manifest={'schema':SCHEMA,'product':PRODUCT,'architecture':'arm64','kind':'application','version':version,'sequence':sequence,'key_id':key_id,'minimum_updater_schema':SCHEMA,'files':files}
        metadata=json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()+b'\n';_manifest(metadata,key_id,0)
        (work/'manifest.json').write_bytes(metadata)
        _openssl(['pkeyutl','-sign','-rawin','-inkey',str(private),'-in',str(work/'manifest.json'),'-out',str(work/'manifest.sig')])
        with output.open('xb') as raw:
            try:
                with zipfile.ZipFile(raw,'w',zipfile.ZIP_DEFLATED) as archive:
                    for name,data in [('manifest.json',metadata),('manifest.sig',(work/'manifest.sig').read_bytes()),*[('payload/'+name,contents[name]) for name in sorted(contents)]]:
                        info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.create_system=3;info.external_attr=(stat.S_IFREG|0o644)<<16;info.compress_type=zipfile.ZIP_DEFLATED
                        archive.writestr(info,data)
                raw.flush();os.fsync(raw.fileno())
            except BaseException:
                output.unlink(missing_ok=True);raise
        try:verified=verify_bundle(output,public)
        except BaseException:output.unlink(missing_ok=True);raise
    return {'version':version,'sequence':sequence,'key_id':key_id,'archive_sha256':verified.archive_sha256,'files':len(files),'signed':True}
