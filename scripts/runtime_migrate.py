"""Explicit production frozen-runtime plan/install/recover/rollback entry.

The installed command has no alternate root, key, hardware override or factory
provisioning mode. Module-level APIs allow isolated fixture tests only.
"""
from contextlib import contextmanager
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import uuid

TOOLS=Path('/usr/local/lib/dmr-runtime-migration')
TOOL_FILES=frozenset(('runtime_bundle.py','runtime_store.py','runtime_lifecycle.py','runtime_device.py','runtime_migrate.py'))


def live_bootstrap():
    if os.name!='posix' or os.geteuid()!=0 or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise ValueError('Requires the installed root-owned isolated runtime migration command')
    if Path(__file__).absolute()!=TOOLS/'runtime_migrate.py':raise ValueError('Runtime tools must be installed at the fixed path')
    path=Path('/')
    for part in TOOLS.parts[1:]:
        path=path/part;info=path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            raise ValueError('Untrusted runtime tool directory')
    if {p.name for p in TOOLS.iterdir()}!=TOOL_FILES:raise ValueError('Unexpected runtime tool contents')
    for name in TOOL_FILES:
        info=(TOOLS/name).lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o644:
            raise ValueError('Untrusted runtime tool file')
    sys.path.insert(0,str(TOOLS))

if __name__=='__main__':
    try:live_bootstrap()
    except (OSError,ValueError) as error:raise SystemExit(str(error))

from runtime_bundle import MAX_TOTAL, PRODUCT, digest, integer, public_id, regular, strict_json, verify
from runtime_device import probe, require_target
from runtime_lifecycle import RuntimeLifecycle
from runtime_store import RuntimeStore, RuntimeStoreError, sync


def trusted_key(store):
    store.path('etc/dmr-updates')
    path=store.root/'etc/dmr-updates/release-ed25519.der'
    key_id=public_id(regular(path,4096,trusted=True))
    trust=store.inspect()['metadata']['release_trust']
    bootstrap=strict_json(regular(store.root/'etc/dmr-updates/bootstrap.json',65536,trusted=True))
    if (trust.get('configured') is not True or trust.get('key_id')!=key_id
        or not isinstance(bootstrap,dict) or set(bootstrap)!={'schema','product','key_id','minimum_sequence'}
        or type(bootstrap['schema']) is not int or bootstrap['schema']!=1 or bootstrap['product']!=PRODUCT
        or bootstrap['key_id']!=key_id or not integer(bootstrap['minimum_sequence'])):
        raise RuntimeStoreError('Existing release trust differs; runtime migration cannot rotate it')
    return path,key_id


@contextmanager
def staged(store,source):
    # Freeze the exact input bytes in private root-owned storage before any
    # verification. No later path reopen of the user's upload is used.
    if len(list(store.state_dir.glob('.input-*.zip')))>=32:raise RuntimeStoreError('Runtime input retention limit reached; no files removed')
    data=regular(Path(source),MAX_TOTAL+65536)
    path=store.state_dir/('.input-'+uuid.uuid4().hex+'.zip')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        sync(store.state_dir)
        yield path
    finally:
        if path.exists():path.unlink();sync(store.state_dir)


class DeviceLifecycle(RuntimeLifecycle):
    def __init__(self,store,*,package=None,recovery=False,backend=None):
        super().__init__(store,recovery=recovery,backend=backend)
        self.package=Path(package) if package is not None else None
        self.device=None;self.verified=None
    def check(self,*,create_binding=False):
        self.device=probe(self.root)
        key,key_id=trusted_key(self.store)
        binding_path=self.store.state_dir/'device.json'
        identity={k:self.device[k] for k in ('compatible','architecture','os_id','os_major')}
        identity['compatible']=sorted(identity['compatible'])
        expected={'schema':1,'key_id':key_id,'device':identity}
        if os.path.lexists(binding_path):
            if strict_json(regular(binding_path,16384,trusted=True,secret=True))!=expected:
                raise RuntimeStoreError('Runtime device binding differs; preserved for inspection')
        elif self.package is None:raise RuntimeStoreError('No established runtime device binding')
        if self.package is not None:
            state=self.store.state();old=self.store.inspect()
            self.verified=verify(self.package,key,max(state['floor'],old['floor']))
            require_target(self.verified.manifest,self.device)
            self.store.launcher_normalization(self.verified)
        if create_binding and not os.path.lexists(binding_path):
            temporary=self.store.state_dir/('.device-'+uuid.uuid4().hex)
            fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
            try:
                with os.fdopen(fd,'wb') as stream:stream.write((json.dumps(expected,sort_keys=True)+'\n').encode());stream.flush();os.fsync(stream.fileno())
                os.replace(temporary,binding_path);sync(self.store.state_dir)
            finally:
                if temporary.exists():temporary.unlink()
        return key
    @contextmanager
    def hold(self):
        # RuntimeStore holds the global lock before invoking us. Device/trust
        # admission runs under package locks, before pausing either Web service.
        with self.package_locks():
            self.check(create_binding=self.package is not None)
            with self._hold():yield


def main(argv=None):
    parser=argparse.ArgumentParser(description='Explicit signed frozen-runtime migration; never reboots or flashes firmware')
    actions=parser.add_subparsers(dest='action',required=True)
    for action in ('plan','install'):actions.add_parser(action).add_argument('package',type=Path)
    for action in ('recover','rollback'):actions.add_parser(action)
    args=parser.parse_args(argv)
    store=RuntimeStore('/')
    if args.action in ('plan','install'):
        with staged(store,args.package) as package:
            guard=DeviceLifecycle(store,package=package)
            if args.action=='plan':
                with store.lock(),guard.package_locks():
                    guard.check();store._admit(store.state(),capacity=True);guard.power_idle();guard.snapshot()
                    guard.backend.fresh(store.library,control=True)
                    result={'planned':True,'installed':False,'device':guard.device,'version':guard.verified.manifest['version'],'sequence':guard.verified.manifest['sequence'],'archive_sha256':guard.verified.archive_sha256,'system_launcher_eol_repair':store.launcher_normalization(guard.verified)}
            else:result=store.install(package,store.root/'etc/dmr-updates/release-ed25519.der',guard=guard,health=guard.health)
    else:
        guard=DeviceLifecycle(store,recovery=args.action=='recover')
        result=store.recover(guard=guard) if args.action=='recover' else store.rollback(guard=guard,health=guard.health)
    print(json.dumps(result,sort_keys=True));return 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        print(json.dumps({'ok':False,'error':str(error)}),file=sys.stderr);raise SystemExit(1)
