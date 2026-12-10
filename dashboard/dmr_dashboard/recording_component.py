# SPDX-License-Identifier: GPL-2.0-or-later
"""Fixed recorder service definitions and installation checks."""
from pathlib import Path
import os
from .update_bundle import _under,_read_regular
EXPECTED={'etc/systemd/system/dmr-recording.service': b'[Unit]\nDescription=Optional local DMR recording and playback service\nRequires=dmr-app-recover.service\nAfter=dmr-app-recover.service systemd-tmpfiles-setup.service local-fs.target\nStartLimitIntervalSec=120\nStartLimitBurst=5\n\n[Service]\nType=simple\nUser=dmr-recorder\nGroup=dmr-recorder\nEnvironment=PYTHONPATH=/opt/dmr-dashboard\nExecStart=/usr/bin/python3 -B -m dmr_dashboard.recording_service serve\nRestart=on-failure\nRestartSec=5\nTimeoutStopSec=25\nUMask=0077\nNice=10\nCPUQuota=50%\nCPUWeight=25\nIOWeight=10\nMemoryHigh=96M\nMemoryMax=128M\nTasksMax=24\nAmbientCapabilities=CAP_NET_RAW\nCapabilityBoundingSet=CAP_NET_RAW\nNoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=full\nProtectHome=true\nProtectKernelTunables=true\nProtectKernelModules=true\nProtectControlGroups=true\nRestrictSUIDSGID=true\nLockPersonality=true\nRestrictAddressFamilies=AF_UNIX AF_PACKET\nReadOnlyPaths=/run/lock\n\n[Install]\nWantedBy=multi-user.target\n', 'etc/systemd/system/dmr-recording-prepare.service': b'[Unit]\nDescription=Prepare the explicitly configured local DMR recording directory\nAfter=local-fs.target\n\n[Service]\nType=oneshot\nGroup=dmr-dashboard\nEnvironment=PYTHONPATH=/opt/dmr-dashboard\nExecStart=/usr/bin/python3 -B -m dmr_dashboard.recording_service prepare\nExecStartPost=/usr/bin/systemctl --no-block start dmr-recording.service\nUMask=0077\nNoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=full\nProtectHome=true\nProtectKernelTunables=true\nProtectControlGroups=true\n# This fixed root preparer must set SGID on the RPC directory.\n# The non-root recorder retains RestrictSUIDSGID=true.\nRestrictSUIDSGID=false\nCapabilityBoundingSet=CAP_CHOWN CAP_DAC_OVERRIDE CAP_FOWNER\nRestrictAddressFamilies=AF_UNIX\n', 'usr/lib/tmpfiles.d/dmr-recording.conf': b'f /run/lock/dmr-recording-writes.lock 0640 root dmr-recorder -\nd /run/dmr-recording 2750 dmr-recorder dmr-dashboard -\n'}

def installed(root=Path('/')):
    try:
        for name,value in EXPECTED.items():
            if _read_regular(_under(Path(root),name),16384,trusted=True)!=value:return False
        return True
    except (OSError,ValueError):return False

def effective(root,runner):
    """Reject stale or overridden service commands before root starts them."""
    for name,user,action in (('dmr-recording.service','dmr-recorder','serve'),
                             ('dmr-recording-prepare.service','','prepare')):
        result=runner(['/usr/bin/systemctl','show',name,'--property=FragmentPath',
                       '--property=ExecStart','--property=User','--property=ExecStartPost'],
                      capture_output=True,text=True,check=True,timeout=5)
        values=dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
        if values.get('FragmentPath')!=str(Path(root)/'etc/systemd/system'/name):return False
        if values.get('User','') not in (user,'root' if not user else user):return False
        command='argv[]=/usr/bin/python3 -B -m dmr_dashboard.recording_service '+action
        if command not in [part.strip(' {}') for part in values.get('ExecStart','').split(';')]:return False
        if action=='prepare':
            post='argv[]=/usr/bin/systemctl --no-block start dmr-recording.service'
            if post not in [part.strip(' {}') for part in values.get('ExecStartPost','').split(';')]:return False
    return True


def maintenance_ready(root=Path('/')):
    """Installation requires a verified frozen worker with recording support."""
    from .update_bundle import _json
    from .update_admin import runtime_ready
    try:
        metadata=_json(_read_regular(_under(Path(root),'usr/lib/dmr-updater/runtime.json'),131072,trusted=True))
        return (isinstance(metadata,dict) and type(metadata.get('recording_maintenance_schema')) is int
                and metadata['recording_maintenance_schema']==1 and runtime_ready(root)
                and b'\nRECORDING_SYSTEM_MAINTENANCE_SCHEMA = 1\n' in _read_regular(_under(Path(root),'usr/lib/dmr-updater/dmr_dashboard/system_updates.py'),1024*1024,trusted=True))
    except (OSError,ValueError):return False


def maintenance_guard(root=Path('/')):
    # Legacy workers understand the original write-guard capability, not a new
    # optional field. Refuse them before they stop applications under a recorder.
    root=Path(root)
    present=any(os.path.lexists(root/name) for name in EXPECTED)
    present=present or os.path.lexists(root/'run/dmr-recording/service.sock')
    return not present or maintenance_ready(root)


def application_ready(root=Path('/')):
    from .update_bundle import _json
    from .update_worker import recording_interface
    try:
        path=_under(Path(root),'opt/dmr-dashboard/dmr_dashboard/recording-interface.json')
        system=_under(Path(root),'opt/dmr-dashboard/dmr_dashboard/recording-system-interface.json')
        value=_json(_read_regular(system,4096,trusted=True))
        return (recording_interface(_json(_read_regular(path,4096,trusted=True)))
                and isinstance(value,dict) and set(value)=={'schema','persistent_system_fence_schema'}
                and all(type(v) is int and v==1 for v in value.values()))
    except (OSError,ValueError):return False
