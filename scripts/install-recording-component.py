#!/usr/bin/env python3
"""Install the optional recorder units/account. Never start radio or reboot."""
import argparse
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import uuid

def install(root=Path('/'),*,runner=None,account=None):
    root=Path(root)
    if root!=Path('/') and (runner is None or account is None):
        raise ValueError('Fixture installation requires simulated commands and account')
    sys.path.insert(0,str(root/'opt/dmr-dashboard'))
    from dmr_dashboard.recording_component import EXPECTED,maintenance_ready,application_ready
    from dmr_dashboard import update_bundle as bundles
    from dmr_dashboard.maintenance import configuration_write,configuration_lock
    run=runner or subprocess.run
    with configuration_write(root),configuration_lock(root/'run/lock/dmr-recording-writes.lock',timeout=.2):
        if not maintenance_ready(root):raise ValueError('Install verified recording-aware maintenance runtime before the recorder')
        if not application_ready(root):raise ValueError('Install a compatible recording application before the recorder')
        for name,value in EXPECTED.items():
            target=bundles._under(root,name)
            if os.path.lexists(target) and bundles._read_regular(target,16384,trusted=True)!=value:
                raise ValueError('Unknown recording component file; no replacement performed')
        supplied_account=account is not None
        if account is None:
            try:account=pwd.getpwnam('dmr-recorder')
            except KeyError:
                run(['/usr/sbin/useradd','--system','--no-create-home','--user-group',
                     '--shell','/usr/sbin/nologin','dmr-recorder'],check=True,capture_output=True,timeout=15)
                account=pwd.getpwnam('dmr-recorder')
        if not supplied_account:
            import grp
            if (account.pw_uid==0 or account.pw_shell not in ('/usr/sbin/nologin','/sbin/nologin','/bin/false')
                or account.pw_gid!=grp.getgrnam('dmr-recorder').gr_gid):
                raise ValueError('Unexpected existing recording account')
        lock=root/'run/lock/dmr-recording-writes.lock'
        info=lock.lstat()
        import stat
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1:
            raise ValueError('Unsafe recording write lock')
        # Keep the same inode: existing Power/recording flock holders remain valid.
        os.chown(lock,0,account.pw_gid);os.chmod(lock,0o640)
        for name,value in EXPECTED.items():
            target=bundles._under(root,name);target.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
            if target.exists():continue
            temporary=target.with_name('.recording-'+uuid.uuid4().hex)
            try:
                with temporary.open('xb') as file:
                    file.write(value);os.fchmod(file.fileno(),0o644);file.flush();os.fsync(file.fileno())
                os.replace(temporary,target);bundles._sync_directory(target.parent)
            finally:temporary.unlink(missing_ok=True)
        run(['/usr/bin/systemctl','daemon-reload'],check=True,capture_output=True,timeout=10)
        run(['/usr/bin/systemctl','start','dmr-recording-prepare.service'],check=True,capture_output=True,timeout=20)
        run(['/usr/bin/systemctl','enable','dmr-recording.service'],check=True,capture_output=True,timeout=10)
    return {'installed':True,'recording_setting_unchanged':True,'radio_restarted':False,'rebooted':False,
            'note':'Prepared local storage and queued the component; capture follows the saved explicit authorization.'}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.parse_args()
    if os.geteuid()!=0 or not Path('/etc/dmr-headless-image').is_file():
        raise SystemExit('Run as root on a DMR Desk image')
    print(json.dumps(install()))

if __name__=='__main__':main()
