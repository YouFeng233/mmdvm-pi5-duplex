"""Private app-upgrade snapshots. No restore, network transfer, or service restart."""
import argparse
from contextlib import closing
import hashlib
import io
from itertools import chain
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tarfile
import time
import uuid
from .maintenance import configuration_lock

SOURCES = ('etc/mmdvm-dmr', 'etc/dmr-dashboard', 'etc/NetworkManager/system-connections',
           'etc/cloudflared', 'var/lib/dmr-dashboard', 'var/lib/tailscale')
DATABASES = ('var/lib/dmr-dashboard/auth.sqlite', 'var/lib/dmr-dashboard/calls.sqlite')
MAX_FILE = 16 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
MAX_ENTRIES = 4096


def _safe_path(root, relative):
    current = root
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError('Snapshot source or destination contains a symbolic link')
    return current


def _regular_bytes(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE:
            raise ValueError('Snapshot requires bounded regular files')
        with os.fdopen(fd, 'rb', closefd=False) as source:
            content = source.read(MAX_FILE + 1)
        if len(content) > MAX_FILE:
            raise ValueError('Snapshot file exceeds limit')
        after = os.fstat(fd)
        if (info.st_size, info.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('Snapshot source changed during copy')
        return content, info
    finally:
        os.close(fd)


def _database_bytes(path, work):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE:
        raise ValueError('Invalid snapshot database')
    destination = work / (uuid.uuid4().hex + '.sqlite')
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    deadline = time.monotonic() + 10
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2)) as source:
            page_size = source.execute('PRAGMA page_size').fetchone()[0]
            def progress(status, remaining, total):
                if time.monotonic() > deadline or total * page_size > MAX_FILE:
                    raise ValueError('Database snapshot limit exceeded')
            with closing(sqlite3.connect(destination)) as target:
                source.backup(target, pages=64, progress=progress, sleep=0.02)
                if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise ValueError('Database snapshot validation failed')
        after = path.lstat()
        if not stat.S_ISREG(after.st_mode) or (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
            raise ValueError('Database source was replaced during snapshot')
        content, _ = _regular_bytes(destination)
        return content, info
    finally:
        destination.unlink(missing_ok=True)


def _inventory(root):
    result = {}
    visited = 0
    for relative in SOURCES:
        top = _safe_path(root, relative)
        if not top.exists():
            continue
        candidates = chain((top,), top.rglob('*')) if top.is_dir() else (top,)
        for path in candidates:
            visited += 1
            if visited > MAX_ENTRIES:
                raise ValueError('Snapshot entry limit exceeded')
            name = path.relative_to(root).as_posix()
            _safe_path(root, name)
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                result[name] = path
                continue
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('Unsupported snapshot source type')
            if name.endswith(('-wal', '-shm')) and name[:-4] in DATABASES:
                if not (root / name[:-4]).is_file():
                    raise ValueError('Orphan SQLite state requires recovery')
                continue
            result[name] = path
    return {name: result[name] for name in sorted(result)}


def _fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def create_snapshot(root=Path('/'), *, capability_probe=None):
    root = Path(root).resolve()
    if not (root / 'etc/dmr-headless-image').is_file():
        raise ValueError('Not a DMR Desk image')
    if root == Path('/'):
        if capability_probe is None:
            from .control import request
            from .remote import RemoteConfig
            capabilities = request('maintenance_capabilities')
            remote_schema = getattr(RemoteConfig, 'configuration_lock_schema', None)
        else:
            capabilities = capability_probe()
            remote_schema = capabilities.get('remote_configuration_lock_schema')
        if not capabilities.get('ok') or capabilities.get('configuration_lock_schema') != 1 or remote_schema != 1:
            raise ValueError('Install the coordinated maintenance components before snapshotting')
    lock = root / 'run/lock/dmr-config.lock'
    # Snapshot shares the remote -> configuration suffix of the write lock order.
    with configuration_lock(root / 'run/lock/dmr-remote.lock'), configuration_lock(lock):
        pending = root / 'etc/mmdvm-dmr/.RFPrivacy.pending'
        if os.path.lexists(pending):
            raise ValueError('Recover the privacy transaction before snapshotting')
        inventory = _inventory(root)
        base = _safe_path(root, 'var/backups/dmr-updates')
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_IMODE(base.stat().st_mode) != 0o700 or base.stat().st_uid != os.geteuid():
            raise ValueError('Snapshot directory must be private and owned by the operator')
        identifier = uuid.uuid4().hex
        stage = base / ('.creating-' + identifier)
        stage.mkdir(mode=0o700)
        complete = base / identifier
        try:
            archive = stage / 'snapshot.tar.gz'
            fd = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            entries = []
            total = 0
            databases = 0
            manifest = {'schema': 1, 'kind': 'private-app-upgrade-snapshot', 'snapshot_id': identifier,
                        'entries': entries, 'missing_sources': [name for name in SOURCES if not (root / name).exists()],
                        'never_rollback': ['var/lib/mmdvm-dmr/privacy'],
                        'restore_implemented': False, 'cross_device_restore_supported': False}
            with os.fdopen(fd, 'wb') as raw:
                with tarfile.open(fileobj=raw, mode='w:gz') as output:
                    for name, path in inventory.items():
                        info = path.lstat()
                        if stat.S_ISDIR(info.st_mode):
                            item = tarfile.TarInfo('payload/' + name)
                            item.type, item.mode = tarfile.DIRTYPE, stat.S_IMODE(info.st_mode)
                            item.uid, item.gid = info.st_uid, info.st_gid
                            output.addfile(item)
                            entries.append({'path': name, 'kind': 'directory', 'mode': item.mode,
                                            'uid': item.uid, 'gid': item.gid})
                            continue
                        if name in DATABASES:
                            content, info = _database_bytes(path, stage)
                            databases += 1
                        else:
                            content, info = _regular_bytes(path)
                        total += len(content)
                        if total > MAX_TOTAL:
                            raise ValueError('Snapshot total exceeds limit')
                        item = tarfile.TarInfo('payload/' + name)
                        item.size, item.mode = len(content), stat.S_IMODE(info.st_mode)
                        item.uid, item.gid, item.mtime = info.st_uid, info.st_gid, info.st_mtime
                        output.addfile(item, io.BytesIO(content))
                        entries.append({'path': name, 'kind': 'file', 'sha256': hashlib.sha256(content).hexdigest(),
                                        'bytes': len(content), 'uid': info.st_uid, 'gid': info.st_gid,
                                        'mode': stat.S_IMODE(info.st_mode), 'sqlite_backup': name in DATABASES})
                    if os.path.lexists(pending) or set(inventory) != set(_inventory(root)):
                        raise ValueError('Snapshot source set changed')
                    for entry in entries:
                        if entry['kind'] == 'file' and not entry['sqlite_backup']:
                            content, _ = _regular_bytes(inventory[entry['path']])
                            if hashlib.sha256(content).hexdigest() != entry['sha256']:
                                raise ValueError('Configuration changed during snapshot')
                    content = json.dumps(manifest, indent=2).encode()
                    item = tarfile.TarInfo('manifest.json')
                    item.mode, item.size = 0o600, len(content)
                    output.addfile(item, io.BytesIO(content))
                raw.flush()
                os.fsync(raw.fileno())
            _fsync_directory(stage)
            stage.rename(complete)
            _fsync_directory(base)
            return {'ok': True, 'snapshot_id': identifier, 'private': True,
                    'files': sum(e['kind'] == 'file' for e in entries), 'sqlite_databases': databases,
                    'restore_implemented': False, 'network_transfer_performed': False}
        except BaseException:
            if stage.exists() and not stage.is_symlink() and stage.parent.resolve() == base.resolve():
                shutil.rmtree(stage)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('/'), help='Fixture root; production defaults to /')
    args = parser.parse_args()
    if args.root.resolve() == Path('/') and os.geteuid() != 0:
        parser.error('Production snapshots require the system administrator')
    try:
        result = create_snapshot(args.root)
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(1, 'Configuration snapshot not created; no configuration changed.\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
