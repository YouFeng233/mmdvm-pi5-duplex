#!/usr/bin/env python3
"""Freeze the independent updater in an offline factory image, never a live upgrade."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import shutil
import tempfile
from urllib.parse import urlsplit

MODULES=('system_updates.py','native_update.py','device_profile.py','maintenance.py','update_bundle.py','app_transaction.py','config_snapshot.py','update_worker.py')
PRIVATE=('etc/mmdvm-dmr/settings.json','etc/mmdvm-dmr/Host.ini','etc/mmdvm-dmr/Gateway.ini',
         'etc/mmdvm-dmr/RFPrivacy.key','etc/mmdvm-dmr/Privacy.json','etc/mmdvm-dmr/.RFPrivacy.pending',
         'var/lib/dmr-dashboard/auth.sqlite','etc/cloudflared/token','etc/mmdvm-dmr/configured','var/lib/tailscale/tailscaled.state',
         'var/lib/dmr-updates/request.json','var/lib/dmr-updates/last-result.json','var/lib/dmr-updates/fetch-result.json',
         'var/lib/dmr-updates/index-preview.json','var/lib/dmr-updates/index-stable.json','var/lib/dmr-updates/staging','var/lib/dmr-updates/downloads',
         'var/lib/dmr-updates/job.json','var/lib/dmr-updates/pending.json','var/lib/dmr-updates/state.json',
         'var/lib/dmr-updates/uploads','var/lib/dmr-updates/system-plan.json','var/lib/dmr-updates/system-job.json')

def safe(root,name):
    path=root
    for part in Path(name).parts:
        path=path/part
        if path.is_symlink():raise ValueError('Factory updater destination contains a link')
        if path.exists() and path.is_dir():
            info=path.stat()
            if info.st_uid!=os.geteuid() or info.st_mode&0o022:raise ValueError('Unsafe factory directory')
    return path

TRUST_FILES={'release-ed25519.der','bootstrap.json','channel.json'}
PRODUCT='mmdvm-pi5-duplex'


def read_public(path,limit=16384):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>limit:raise ValueError('Invalid public trust input')
        with os.fdopen(fd,'rb',closefd=False) as stream:content=stream.read(limit+1)
        after=os.fstat(fd)
        if len(content)>limit or (info.st_size,info.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Trust input changed')
        return content
    finally:os.close(fd)


def strict_json(raw):
    def pairs(items):
        value={}
        for key,item in items:
            if key in value:raise ValueError('Duplicate trust field')
            value[key]=item
        return value
    return json.loads(raw,object_pairs_hook=pairs)


def trust_values(directory):
    if directory.is_symlink() or not directory.is_dir() or {p.name for p in directory.iterdir()}!=TRUST_FILES:raise ValueError('Public trust directory must contain exactly three public files')
    key=read_public(directory/'release-ed25519.der',4096)
    if len(key)!=44 or not key.startswith(bytes.fromhex('302a300506032b6570032100')):raise ValueError('Ed25519 SPKI public key required; private keys are forbidden')
    key_id=hashlib.sha256(key).hexdigest()
    bootstrap=strict_json(read_public(directory/'bootstrap.json'))
    if (not isinstance(bootstrap,dict) or set(bootstrap)!={'schema','product','key_id','minimum_sequence'}
        or type(bootstrap['schema']) is not int or bootstrap['schema']!=1 or bootstrap['product']!=PRODUCT or bootstrap['key_id']!=key_id
        or type(bootstrap['minimum_sequence']) is not int or not 0<=bootstrap['minimum_sequence']<2**63):raise ValueError('Invalid public trust bootstrap')
    channel=strict_json(read_public(directory/'channel.json'))
    if (not isinstance(channel,dict) or set(channel)!={'schema','product','name','key_id','index_url'}
        or type(channel['schema']) is not int or channel['schema']!=1 or channel['product']!=PRODUCT
        or channel['key_id']!=key_id or channel['name'] not in ('preview','stable')):raise ValueError('Invalid factory release channel')
    url=channel['index_url']
    if not isinstance(url,str) or len(url)>8192 or any(ord(c)<=32 for c in url):raise ValueError('Invalid public release index URL')
    parsed=urlsplit(url)
    if (parsed.scheme!='https' or not parsed.hostname or parsed.username is not None or parsed.password is not None
        or parsed.query or parsed.fragment or (parsed.port is not None and not 1<=parsed.port<=65535)):raise ValueError('Public HTTPS index URL without credentials or query required')
    payload={'release-ed25519.der':key,'bootstrap.json':(json.dumps(bootstrap,sort_keys=True)+'\n').encode(),'channel.json':(json.dumps(channel,sort_keys=True)+'\n').encode()}
    return payload,bootstrap,channel


def trust_plan(root,deploy):
    source=deploy/'update-trust';target=safe(root,'etc/dmr-updates')
    if not os.path.lexists(source):
        if os.path.lexists(target) and (not target.is_dir() or any(target.iterdir())):raise ValueError('Cannot remove or silently retain existing factory trust without source')
        return None
    payload,bootstrap,channel=trust_values(source)
    existing=False
    if os.path.lexists(target):
        if not target.is_dir():raise ValueError('Invalid trust destination')
        if any(target.iterdir()):
            for name in TRUST_FILES:
                path=safe(root,'etc/dmr-updates/'+name);info=path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o022:raise ValueError('Untrusted factory trust destination')
            old_payload,old_bootstrap,old_channel=trust_values(target)
            if old_payload['release-ed25519.der']!=payload['release-ed25519.der'] or old_channel!=channel:raise ValueError('Factory provisioning cannot rotate existing trust or channel')
            if bootstrap['minimum_sequence']<old_bootstrap['minimum_sequence']:raise ValueError('Factory minimum sequence cannot decrease')
            existing=True
    return {'payload':payload,'bootstrap':bootstrap,'channel':channel,'existing':existing}


def sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def install_trust(root,plan):
    if plan is None:return {'configured':False}
    target=safe(root,'etc/dmr-updates');target.parent.mkdir(parents=True,exist_ok=True)
    if plan['existing']:
        fd,name=tempfile.mkstemp(prefix='.bootstrap-',dir=target)
        try:
            with os.fdopen(fd,'wb') as output:output.write(plan['payload']['bootstrap.json']);os.fchmod(output.fileno(),0o644);output.flush();os.fsync(output.fileno())
            os.replace(name,target/'bootstrap.json');sync_directory(target)
        finally:
            if os.path.exists(name):os.unlink(name)
    else:
        temporary=Path(tempfile.mkdtemp(prefix='.dmr-updates-',dir=target.parent))
        try:
            for name,content in plan['payload'].items():
                fd=os.open(temporary/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644)
                with os.fdopen(fd,'wb') as output:output.write(content);os.fchmod(output.fileno(),0o644);output.flush();os.fsync(output.fileno())
            temporary.chmod(0o755);sync_directory(temporary)
            if target.exists():target.rmdir() # preflight allowed only an empty factory directory
            temporary.rename(target);sync_directory(target.parent)
        finally:
            if temporary.exists() and temporary.parent==target.parent and temporary.name.startswith('.dmr-updates-'):shutil.rmtree(temporary)
    return {'configured':True,'key_id':plan['bootstrap']['key_id'],'minimum_sequence':plan['bootstrap']['minimum_sequence'],
            'channel':plan['channel']['name'],'files_sha256':{name:hashlib.sha256(read_public(target/name)).hexdigest() for name in TRUST_FILES}}


def install(root,source,deploy):
    root=Path(root).resolve();source=Path(source);deploy=Path(deploy)
    if os.environ.get('DMR_IMAGE_BUILD')!='1':raise ValueError('Offline factory build context required')
    if root==Path('/') and (os.geteuid()!=0 or platform.machine() not in ('arm64','aarch64')):raise ValueError('ARM64 factory administrator required')
    if any(os.path.lexists(root/name) for name in PRIVATE):raise ValueError('Configured devices cannot use factory provisioning')
    for name in ('var/lib/dmr-updates','var/backups/dmr-updates'):
        path=safe(root,name)
        if path.exists() and not path.is_dir():raise ValueError('Invalid factory updater storage')
        if name=='var/backups/dmr-updates' and path.exists() and any(path.iterdir()):raise ValueError('Private snapshots cannot enter a factory build')
    trust=trust_plan(root,deploy)
    payload={}
    for name in MODULES:
        path=source/name;info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size>16*1024*1024:raise ValueError('Invalid factory source')
        content=path.read_bytes();compile(content,name,'exec');payload['usr/lib/dmr-updater/dmr_dashboard/'+name]=(content,0o644)
    payload['usr/lib/dmr-updater/dmr_dashboard/__init__.py']=(b'"""Frozen maintenance runtime; independent of the application version."""\n',0o644)
    for relative,origin,mode in (('usr/lib/dmr-updater/entry.py','update-entry.py',0o644),('usr/local/sbin/dmr-app-update','dmr-app-update',0o755),('usr/lib/dmr-updater/system-entry.py','system-update-entry.py',0o644),('usr/local/sbin/dmr-system-update','dmr-system-update',0o755)):
        path=deploy/origin
        if not path.is_file() or path.is_symlink():raise ValueError('Invalid factory entry point')
        payload[relative]=(path.read_bytes(),mode)
    # Validate every destination before modifying this offline image.
    for name in (*payload,'var/lib/dmr-updates','var/backups/dmr-updates','usr/lib/dmr-updater/runtime.json'):safe(root,name)
    for name,(content,mode) in payload.items():
        path=safe(root,name);path.parent.mkdir(parents=True,exist_ok=True,mode=0o755)
        path.write_bytes(content);path.chmod(mode)
    for name in ('var/lib/dmr-updates','var/backups/dmr-updates'):
        path=safe(root,name);path.mkdir(parents=True,exist_ok=True,mode=0o700);path.chmod(0o700)
    recording_schema=1 if b'\nRECORDING_MAINTENANCE_SCHEMA = 1\n' in payload['usr/lib/dmr-updater/dmr_dashboard/update_worker.py'][0] else 0
    metadata={'schema':1,'recording_maintenance_schema':recording_schema,'application_self_update':False,'release_trust':install_trust(root,trust),'files_sha256':{name:hashlib.sha256(content).hexdigest() for name,(content,mode) in payload.items()}}
    path=safe(root,'usr/lib/dmr-updater/runtime.json');path.write_text(json.dumps(metadata,sort_keys=True)+'\n');path.chmod(0o644)
    return metadata

def transition_factory_channel(root,deploy):
    """Same-key transition in a new clean mounted image; never a live device."""
    root=Path(root)
    if (os.environ.get('DMR_IMAGE_BUILD')!='1' or root.is_symlink() or root.resolve()==Path('/') or os.geteuid()!=0
        or any(os.path.lexists(root/name) for name in PRIVATE)):raise ValueError('Clean offline image required for channel transition')
    image=strict_json(read_public(safe(root,'etc/dmr-image.json'),1024*1024))
    if not isinstance(image,dict) or image.get('identity_seed') is not False:raise ValueError('Public factory image required')
    target=safe(root,'etc/dmr-updates')
    if not target.exists() or not any(target.iterdir()):return
    old,old_bootstrap,old_channel=trust_values(target)
    new,new_bootstrap,new_channel=trust_values(Path(deploy)/'update-trust')
    if old['release-ed25519.der']!=new['release-ed25519.der'] or new_bootstrap['minimum_sequence']<old_bootstrap['minimum_sequence']:raise ValueError('Factory transition cannot rotate a key or lower the floor')
    if old_channel==new_channel:return
    # Replace only channel metadata atomically. Public key and bootstrap stay intact;
    # the normal factory installer can subsequently raise its new-image baseline.
    fd,name=tempfile.mkstemp(prefix='.factory-channel-',dir=target)
    try:
        with os.fdopen(fd,'wb') as output:output.write(new['channel.json']);os.fchmod(output.fileno(),0o644);output.flush();os.fsync(output.fileno())
        os.replace(name,target/'channel.json');sync_directory(target)
    finally:
        if os.path.exists(name):os.unlink(name)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('/'))
    parser.add_argument('--source',type=Path,default=Path('/opt/dmr-install/dashboard/dmr_dashboard'))
    parser.add_argument('--deploy',type=Path,default=Path('/opt/dmr-install/deploy'))
    parser.add_argument('--transition-factory-channel',action='store_true',help='Same-key transition in a new clean mounted factory image only')
    args=parser.parse_args()
    if args.transition_factory_channel:transition_factory_channel(args.root,args.deploy)
    install(args.root,args.source,args.deploy)

if __name__=='__main__':main()
