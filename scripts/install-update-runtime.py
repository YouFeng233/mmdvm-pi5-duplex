#!/usr/bin/env python3
"""Freeze the independent updater in an offline factory image, never a live upgrade."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import stat

MODULES=('maintenance.py','update_bundle.py','app_transaction.py','config_snapshot.py','update_worker.py')
PRIVATE=('etc/mmdvm-dmr/settings.json','etc/mmdvm-dmr/Host.ini','etc/mmdvm-dmr/Gateway.ini',
         'etc/mmdvm-dmr/RFPrivacy.key','etc/mmdvm-dmr/Privacy.json','etc/mmdvm-dmr/.RFPrivacy.pending',
         'var/lib/dmr-dashboard/auth.sqlite','etc/cloudflared/token',
         'var/lib/dmr-updates/job.json','var/lib/dmr-updates/pending.json','var/lib/dmr-updates/state.json')

def safe(root,name):
    path=root
    for part in Path(name).parts:
        path=path/part
        if path.is_symlink():raise ValueError('Factory updater destination contains a link')
        if path.exists() and path.is_dir():
            info=path.stat()
            if info.st_uid!=os.geteuid() or info.st_mode&0o022:raise ValueError('Unsafe factory directory')
    return path

def install(root,source,deploy):
    root=Path(root).resolve();source=Path(source);deploy=Path(deploy)
    if os.environ.get('DMR_IMAGE_BUILD')!='1':raise ValueError('Offline factory build context required')
    if root==Path('/') and (os.geteuid()!=0 or platform.machine() not in ('arm64','aarch64')):raise ValueError('ARM64 factory administrator required')
    if any(os.path.lexists(root/name) for name in PRIVATE):raise ValueError('Configured devices cannot use factory provisioning')
    payload={}
    for name in MODULES:
        path=source/name;info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size>16*1024*1024:raise ValueError('Invalid factory source')
        content=path.read_bytes();compile(content,name,'exec');payload['usr/lib/dmr-updater/dmr_dashboard/'+name]=(content,0o644)
    payload['usr/lib/dmr-updater/dmr_dashboard/__init__.py']=(b'"""Frozen maintenance runtime; independent of the application version."""\n',0o644)
    for relative,origin,mode in (('usr/lib/dmr-updater/entry.py','update-entry.py',0o644),('usr/local/sbin/dmr-app-update','dmr-app-update',0o755)):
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
    metadata={'schema':1,'application_self_update':False,'files_sha256':{name:hashlib.sha256(content).hexdigest() for name,(content,mode) in payload.items()}}
    path=safe(root,'usr/lib/dmr-updater/runtime.json');path.write_text(json.dumps(metadata,sort_keys=True)+'\n');path.chmod(0o644)
    return metadata

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('/'))
    parser.add_argument('--source',type=Path,default=Path('/opt/dmr-install/dashboard/dmr_dashboard'))
    parser.add_argument('--deploy',type=Path,default=Path('/opt/dmr-install/deploy'))
    args=parser.parse_args();install(args.root,args.source,args.deploy)

if __name__=='__main__':main()
