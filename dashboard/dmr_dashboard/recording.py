# SPDX-License-Identifier: GPL-2.0-or-later
"""Live authenticated recorder readiness for power admission and recovery."""
import os
from pathlib import Path
import stat
from .update_bundle import _json

def _component_status(root):
    root=Path(root);path=root/'etc/mmdvm-dmr/recording.json'
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as file:
        info=os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1
            or info.st_mode&0o022 or not 0<info.st_size<=16384):
            raise ValueError('Invalid recording configuration')
        raw=_json(file.read(16385))
    if (not isinstance(raw,dict) or type(raw.get('format')) is not int or raw['format']!=1
        or type(raw.get('enabled')) is not bool):
        raise ValueError('Unknown recording configuration')
    from .recording_config import validate
    from .recording_service import configuration_digest
    from .recording_rpc import request
    config=validate(raw)
    status=request('status',socket_path=root/'run/dmr-recording/service.sock')
    if status.get('configuration_digest')!=configuration_digest(config):
        raise ValueError('Recorder has not loaded this configuration')
    expected=next((item['owner'] for item in config['previous'] if item['directory']==config['directory']),None)
    if expected is not None and status.get('primary_owner')!=expected:
        raise ValueError('Recording root identity changed')
    return status

def component_healthy(root=Path('/')):
    """After reboot, new active calls do not make a restored service unhealthy."""
    try:return _component_status(root).get('ready') is True
    except (OSError,ValueError,KeyError,ImportError):return False

def power_ready(root=Path('/')):
    """Only admission requires idle; pending durable archive jobs are allowed."""
    try:
        status=_component_status(root)
        return (status.get('ready') is True
                and type(status.get('active_writers')) is int and status['active_writers']==0
                and type(status.get('queued_frames')) is int and status['queued_frames']==0
                and status.get('busy_io') is False)
    except (OSError,ValueError,KeyError,ImportError):return False
