"""Shared, reentrant process lock for local configuration and maintenance."""
from contextlib import contextmanager
from functools import wraps
import os
from pathlib import Path
import stat
import threading
import time
try:
    import fcntl
except ImportError:
    fcntl = None

class MaintenanceBusy(OSError):
    """A checked lock is temporarily held, not an invalid lock or update state."""
    def __init__(self,path):
        super().__init__('Configuration maintenance is busy')
        self.lock_name=Path(path).name

CONFIG_LOCK = Path('/run/lock/dmr-config.lock')
_threads = threading.RLock()
_held = {}


@contextmanager
def configuration_lock(path=None, timeout=10):
    if fcntl is None:
        raise OSError('Configuration maintenance requires Linux')
    path = Path(path or CONFIG_LOCK)
    if not _threads.acquire(timeout=timeout):
        raise MaintenanceBusy(path)
    entered = False
    try:
        if path not in _held:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) & 0o022:
                    raise OSError('Invalid configuration lock')
                deadline = time.monotonic() + timeout
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise MaintenanceBusy(path) from None
                        time.sleep(0.02)
            except BaseException:
                os.close(fd)
                raise
            _held[path] = [fd, 0]
        _held[path][1] += 1
        entered = True
        yield
    finally:
        if entered:
            _held[path][1] -= 1
            if not _held[path][1]:
                os.close(_held[path][0])
                del _held[path]
        _threads.release()



@contextmanager
def configuration_write(root):
    """Exclude the updater for the whole write, and reject interrupted updates.

    All writers take update -> remote -> configuration locks in that order.
    The update lock is deliberately short-waiting so web requests fail promptly.
    Readers do not need it, allowing a health probe during maintenance.
    """
    root = Path(root)
    with configuration_lock(root / 'run/lock/dmr-updates.lock', timeout=0.2):
        with configuration_lock(root / 'run/lock/dmr-remote.lock'), configuration_lock(root / 'run/lock/dmr-config.lock'):
            if any(os.path.lexists(root / ('var/lib/dmr-updates/' + name)) for name in ('pending.json', 'job.json')):
                raise OSError('Application update requires recovery; configuration changes are unavailable')
            yield


def serialized_configuration(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        if self.dry_run:
            return method(self, *args, **kwargs)
        root = self.maintenance_root
        message = args[0] if args else kwargs.get('message')
        read_only = (isinstance(message, dict) and
                     message.get('operation') in getattr(self, 'configuration_read_operations', ()))
        scope = configuration_lock(root / 'run/lock/dmr-config.lock') if read_only else configuration_write(root)
        with scope:
            return method(self, *args, **kwargs)
    return guarded
