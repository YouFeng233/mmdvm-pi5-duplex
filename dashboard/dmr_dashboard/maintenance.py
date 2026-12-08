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

CONFIG_LOCK = Path('/run/lock/dmr-config.lock')
_threads = threading.RLock()
_held = {}


@contextmanager
def configuration_lock(path=None, timeout=10):
    if fcntl is None:
        raise OSError('Configuration maintenance requires Linux')
    path = Path(path or CONFIG_LOCK)
    if not _threads.acquire(timeout=timeout):
        raise OSError('Configuration maintenance is busy')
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
                            raise OSError('Configuration maintenance is busy') from None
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


def serialized_configuration(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        if self.dry_run:
            return method(self, *args, **kwargs)
        with configuration_lock():
            return method(self, *args, **kwargs)
    return guarded
