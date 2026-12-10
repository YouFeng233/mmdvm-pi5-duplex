# SPDX-License-Identifier: GPL-2.0-or-later
"""Fixed recorder service definitions and installation checks."""
from pathlib import Path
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
