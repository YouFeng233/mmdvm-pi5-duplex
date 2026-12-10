#!/usr/bin/env python3
"""Install the guarded reboot unit; never start or enable a reboot job."""
import argparse
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import uuid

OLD_UNIT=b"""[Unit]
Description=Administrator requested reboot after DMR system maintenance

[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl reboot --no-block
UMask=0077
"""

def install(root,unit,*,runner=None):
    root=Path(root)
    if root!=Path('/') and runner is None:raise ValueError('Fixture roots require a simulated systemctl')
    sys.path.insert(0,str(root/'opt/dmr-dashboard'))
    from dmr_dashboard.power import EXPECTED_UNIT
    from dmr_dashboard import update_bundle as bundles
    from dmr_dashboard.maintenance import configuration_write
    with configuration_write(root):
        target=bundles._under(root,'etc/systemd/system/dmr-system-reboot.service')
        old=bundles._read_regular(target,16384,trusted=True)
        new=Path(unit).read_bytes()
        if new!=EXPECTED_UNIT or old not in (OLD_UNIT,EXPECTED_UNIT):raise ValueError('Unexpected reboot unit; no changes made')
        if old==new:return {'changed':False,'reboot_executed':False}
        backups=bundles._under(root,'var/backups/dmr-power')
        backups.mkdir(parents=True,exist_ok=True,mode=0o700)
        backup=backups/(uuid.uuid4().hex+'.service')
        with backup.open('xb') as f:f.write(old);os.fchmod(f.fileno(),0o600);f.flush();os.fsync(f.fileno())
        def replace(data):
            temporary=target.with_name('.dmr-power-'+uuid.uuid4().hex)
            try:
                with temporary.open('xb') as f:f.write(data);os.fchmod(f.fileno(),0o644);f.flush();os.fsync(f.fileno())
                os.replace(temporary,target);bundles._sync_directory(target.parent)
            finally:temporary.unlink(missing_ok=True)
        command=runner or subprocess.run
        try:
            replace(new)
            command(['/usr/bin/systemctl','daemon-reload'],check=True,capture_output=True,text=True,timeout=10)
        except BaseException:
            replace(old)
            command(['/usr/bin/systemctl','daemon-reload'],check=True,capture_output=True,text=True,timeout=10)
            raise
    return {'changed':True,'reboot_executed':False,'backup_created':True}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--unit',type=Path,default=Path(__file__).resolve().parents[1]/'deploy/systemd/dmr-system-reboot.service');a=p.parse_args()
    if os.geteuid()!=0 or not Path('/etc/dmr-headless-image').is_file():raise SystemExit('Run as root on a DMR Desk image')
    import json
    print(json.dumps(install(Path('/'),a.unit)))

if __name__=='__main__':main()
