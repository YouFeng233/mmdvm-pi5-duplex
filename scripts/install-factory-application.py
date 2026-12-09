#!/usr/bin/env python3
"""Seed exact signed application bytes into an offline public factory image.

This is a build step, never an installed-device update mechanism. A failed build
must be discarded. The signed archive remains immutable, including line endings.
"""
import argparse
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import zipfile

from dmr_dashboard import update_bundle as bundles
from dmr_dashboard.update_admin import runtime_ready

spec=importlib.util.spec_from_file_location('factory_runtime',Path(__file__).with_name('install-update-runtime.py'))
runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
TEXT={'.py','.js','.css','.html','.json','.svg','.txt','.md'}
TEXT_NAMES={'LICENSE','COPYING','NOTICE','AUTHORS'}
RECORD='usr/lib/dmr-updater/factory-application.json'


def tree(directory,*,trusted=True):
    """Bounded regular application tree; generated Python caches are ignored."""
    result={}
    def walk(path):
        info=path.lstat()
        if stat.S_ISLNK(info.st_mode):raise ValueError('Application links refused')
        if stat.S_ISDIR(info.st_mode):
            if trusted and (info.st_uid!=os.geteuid() or info.st_mode&0o022):raise ValueError('Unsafe application directory')
            for child in sorted(path.iterdir()):
                if child.name=='__pycache__':
                    if child.is_symlink() or not child.is_dir():raise ValueError('Invalid cache directory')
                    continue
                walk(child)
        else:
            name='dmr_dashboard/'+path.relative_to(directory).as_posix();bundles._path(name)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:raise ValueError('Application must contain regular unlinked files')
            if trusted and (info.st_uid!=os.geteuid() or info.st_mode&0o022):raise ValueError('Unsafe application file')
            result[name]=bundles._read_regular(path,bundles.MAX_FILE,trusted=trusted)
            if len(result)>bundles.MAX_FILES or sum(map(len,result.values()))>bundles.MAX_TOTAL:raise ValueError('Application tree exceeds limits')
    walk(directory)
    return result


def normalized(name,data):
    if Path(name).suffix.lower() in TEXT or Path(name).name in TEXT_NAMES:
        return data.decode('utf-8').replace('\r\n','\n').encode('utf-8')
    return data


def check_context(root,deploy):
    if os.environ.get('DMR_IMAGE_BUILD')!='1' or os.geteuid()!=0:raise ValueError('Offline factory administrator required')
    if root.is_symlink() or root.resolve()==Path('/'):raise ValueError('An explicit offline mounted image root is required')
    root=root.resolve()
    info=root.stat()
    if info.st_uid!=0 or info.st_mode&0o022:raise ValueError('Unsafe offline image root')
    runtime.safe(root,'etc/dmr-headless-image')
    if not (root/'etc/dmr-headless-image').is_file():raise ValueError('Missing factory image marker')
    metadata=bundles._json(bundles._read_regular(runtime.safe(root,'etc/dmr-image.json'),1024*1024,trusted=True))
    if metadata.get('identity_seed') is not False:raise ValueError('Only public factory-clean images are permitted')
    if any(os.path.lexists(root/name) for name in runtime.PRIVATE):raise ValueError('Configured image refused')
    for name in ('var/lib/dmr-updates','var/backups/dmr-updates'):
        path=runtime.safe(root,name)
        if path.exists() and (not path.is_dir() or any(path.iterdir())):raise ValueError('Update history or private snapshots refused')
    plan=runtime.trust_plan(root,deploy)
    if plan is None or not plan['existing']:raise ValueError('Installed factory release trust required')
    return root,plan


def seed(root,source,deploy,archive,*,verify_only=False):
    root,plan=check_context(Path(root),Path(deploy))
    key,key_id,floor=bundles._load_trust(root)
    verified=bundles.verify_bundle(archive,key)
    if verified.manifest['sequence']!=floor or floor!=plan['bootstrap']['minimum_sequence']:
        raise ValueError('Factory baseline sequence must equal installed bootstrap minimum')
    with zipfile.ZipFile(io.BytesIO(verified._archive)) as package:
        payload={name:package.read('payload/'+name) for name in verified.manifest['files']}
    # Windows bind mounts can report mode 0777. These external source bytes are
    # comparison input only; every installed byte comes from the signed archive.
    actual_source=tree(Path(source),trusted=False)
    generated={'dmr_dashboard/software.json'} if verified.profile is not None else set()
    # The signed profile is generated from release inputs. Native bytes must
    # additionally equal the separately installed, provenance-checked factory cores.
    for name in (verified.profile or {}).get('components',{}):
        member='dmr_dashboard/native/'+name
        if member not in actual_source:
            executable=root/'usr/local/bin'/name
            if executable.is_symlink():
                if os.readlink(executable)!='/opt/dmr-dashboard/dmr_dashboard/native/'+name:raise ValueError('Unrecognized factory core link')
                executable=root/'opt/dmr-dashboard'/member
            if bundles._read_regular(executable,bundles.MAX_FILE,trusted=True)!=payload[member]:raise ValueError('Factory native build differs from signed software')
            generated.add(member)
    if set(actual_source)!=set(payload)-generated.intersection(set(payload)-set(actual_source)) or any(normalized(name,data)!=normalized(name,payload[name]) for name,data in actual_source.items()):
        raise ValueError('Source differs substantively from signed application')
    target=runtime.safe(root,'opt/dmr-dashboard/dmr_dashboard')
    old=tree(target)
    record={'schema':1,'version':verified.manifest['version'],'sequence':floor,'key_id':key_id,
            'archive_sha256':verified.archive_sha256,'files':verified.manifest['files']}
    record_path=runtime.safe(root,RECORD)
    if verify_only:
        if old!=payload:raise ValueError('Image application differs from signed payload')
        if bundles._json(bundles._read_regular(record_path,1024*1024,trusted=True))!=record:raise ValueError('Factory application record differs')
        if not runtime_ready(root):raise ValueError('Frozen updater integrity failed')
        for name in runtime.MODULES:
            frozen=runtime.safe(root,'usr/lib/dmr-updater/dmr_dashboard/'+name)
            if frozen.read_bytes()!=payload['dmr_dashboard/'+name]:raise ValueError('Frozen updater differs from signed application')
    else:
        if any(target.parent.glob('.factory-*')):raise ValueError('Incomplete factory build; discard candidate image')
        candidate=Path(tempfile.mkdtemp(prefix='.factory-candidate-',dir=target.parent));previous=candidate.with_name('.factory-previous-'+candidate.name.rsplit('-',1)[-1])
        try:
            for name,data in payload.items():
                path=candidate/Path(name).relative_to('dmr_dashboard');path.parent.mkdir(parents=True,exist_ok=True,mode=0o755)
                with path.open('xb') as output:
                    output.write(data);os.fchmod(output.fileno(),0o755 if name.startswith('dmr_dashboard/native/') else 0o644);output.flush();os.fsync(output.fileno())
            for path in sorted((p for p in candidate.rglob('*') if p.is_dir()),reverse=True):
                path.chmod(0o755);runtime.sync_directory(path)
            candidate.chmod(0o755);runtime.sync_directory(candidate)
            target.rename(previous);candidate.rename(target);runtime.sync_directory(target.parent)
            runtime.install(root,target,Path(deploy))
            if (verified.profile or {}).get('components'):
                from dmr_dashboard.native_update import install_factory_links
                install_factory_links(root,verified.profile)
            record_path.write_text(json.dumps(record,sort_keys=True)+'\n');record_path.chmod(0o644)
            with record_path.open('rb') as stream:os.fsync(stream.fileno())
            runtime.sync_directory(record_path.parent)
            shutil.rmtree(previous);runtime.sync_directory(target.parent)
        finally:
            if candidate.exists():shutil.rmtree(candidate)
        return seed(root,source,deploy,archive,verify_only=True)
    return {'schema':1,'verified':True,'version':record['version'],'sequence':floor,'key_id':key_id,
            'archive_sha256':record['archive_sha256'],'file_count':len(payload),'exact_signed_bytes':True,'frozen_runtime_verified':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('root','source','deploy','archive'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--verify-only',action='store_true');args=parser.parse_args()
    print(json.dumps(seed(args.root,args.source,args.deploy,args.archive,verify_only=args.verify_only),sort_keys=True))


if __name__=='__main__':main()
