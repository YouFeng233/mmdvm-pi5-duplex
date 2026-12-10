# SPDX-License-Identifier: GPL-2.0-or-later
"""Recording component admission used by the administrator reboot guard."""
import os
from pathlib import Path
import stat
from .update_bundle import _json

def power_ready(root=Path('/')):
    """Fail closed until the authenticated local recorder proves its state.

    Merely finding an idle SQLite index or an old status file is insufficient.
    Pending durable archives are allowed; unfinished writes/queued frames are not.
    """
    try:
        root=Path(root)
        path=root/'etc/mmdvm-dmr/recording.json'
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as file:
            info=os.fstat(file.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1
                or info.st_mode&0o022 or not 0<info.st_size<=16384):
                return False
            config=_json(file.read(16385))
        if (not isinstance(config,dict) or type(config.get('format')) is not int
            or config['format']!=1 or type(config.get('enabled')) is not bool):
            return False
        from .recording_rpc import request
        status=request('status',socket_path=root/'run/dmr-recording/service.sock')
        return (status.get('ready') is True
                and type(status.get('active_writers')) is int and status['active_writers']==0
                and type(status.get('queued_frames')) is int and status['queued_frames']==0
                and status.get('busy_io') is False)
    except (OSError,ValueError,KeyError,ImportError):
        return False
