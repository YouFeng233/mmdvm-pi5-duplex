#!/bin/sh
# Revise an existing factory-clean public image into a new file only.
set -eu
base=/image/dmr-pi5-dev.img
image=/output/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ ! -e "$image" ] || { echo 'Refusing overwrite' >&2; exit 1; }
cp --reflink=auto --sparse=always "$base" "$image"
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); assert b[510:]==b"\x55\xaa"; p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
cleanup() {
 for path in run sys proc dev ''; do umount -R "$root${path:+/$path}" 2>/dev/null || true; done
 losetup -d "$loop"; rmdir "$root"
}
trap cleanup EXIT INT TERM
mount "$loop" "$root"
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import os,json
r=Path(os.environ['ROOT'])
m=json.loads((r/'etc/dmr-image.json').read_text())
assert m['identity_seed'] is False, 'Only a public factory-clean base is permitted'
for p in ['etc/dmr-ui-selftest-image','etc/dmr-power-selftest-image','usr/local/bin/chromium','etc/systemd/system.conf.d/zzzz-dmr-qemu.conf','var/lib/dmr-dashboard/auth.sqlite','etc/mmdvm-dmr/settings.json','etc/mmdvm-dmr/configured','etc/cloudflared/token']:
 assert not (r/p).exists(),p
assert not list((r/'var/lib/dmr-ids').iterdir())
PY
mount --rbind /dev "$root/dev"; mount --make-rslave "$root/dev"
mount -t proc proc "$root/proc"
mount -t sysfs sysfs "$root/sys"
mount -t tmpfs tmpfs "$root/run"
cp -a /project/deploy/. "$root/opt/dmr-install/deploy/"
cp -a /project/dashboard/. "$root/opt/dmr-install/dashboard/"
cp -a /project/dashboard/dmr_dashboard/. "$root/opt/dmr-dashboard/dmr_dashboard/"
chown -R root:root "$root/opt/dmr-dashboard" "$root/opt/dmr-install"
find "$root/opt/dmr-dashboard" "$root/opt/dmr-install" -type d -exec chmod 755 {} +
find "$root/opt/dmr-dashboard" "$root/opt/dmr-install" -type f -exec chmod 644 {} +
install -m 755 /project/deploy/kiosk/dmr-kiosk "$root/usr/local/bin/dmr-kiosk"
install -m 755 /project/scripts/inspect-device.py "$root/usr/local/bin/dmr-inspect"
install -m 644 /project/deploy/systemd/00-dmr-defaults.preset "$root/etc/systemd/system-preset/"
install -m 755 /project/deploy/kiosk/dmr-desktop-setup "$root/usr/local/sbin/dmr-desktop-setup"
install -m 755 /project/deploy/headless-setup "$root/usr/local/sbin/dmr-headless-setup"
install -m 644 /project/deploy/systemd/dmr-ssh-hostkeys.service "$root/etc/systemd/system/"
chroot "$root" /usr/local/sbin/dmr-headless-setup
for unit in rpcbind.service rpcbind.socket nfs-client.target nfs-blkmap.service; do
 if [ -e "$root/usr/lib/systemd/system/$unit" ]; then chroot "$root" systemctl disable "$unit"; fi
done
chroot "$root" systemctl mask rpcbind.service rpcbind.socket
chroot "$root" /usr/bin/env PYTHONPATH=/opt/dmr-dashboard python3 -B -m unittest discover -s /opt/dmr-install/dashboard/tests -v > /output/rootfs-tests.log 2>&1
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import os,json,hashlib,datetime,re
r=Path(os.environ['ROOT'])
checks={
 'no_identity_database':not list((r/'var/lib/dmr-ids').iterdir()),
 'no_auth_database':not (r/'var/lib/dmr-dashboard/auth.sqlite').exists(),
 'no_dmr_settings':not (r/'etc/mmdvm-dmr/settings.json').exists(),
 'no_configured_marker':not (r/'etc/mmdvm-dmr/configured').exists(),
 'no_tunnel_token':not (r/'etc/cloudflared/token').exists(),
 'no_test_diagnostics':all(not (r/p).exists() for p in ['etc/dmr-ui-selftest-image','etc/dmr-power-selftest-image','usr/local/bin/chromium','etc/systemd/system.conf.d/zzzz-dmr-qemu.conf']),
 'headless_account_ready':any(line.startswith('pi-star:x:1000:') and line.endswith(':/home/pi-star:/bin/bash') for line in (r/'etc/passwd').read_text().splitlines()),
 'os_wizard_disabled':not (r/'etc/xdg/autostart/piwiz.desktop').exists() and 'autologin-user=rpi-first-boot-wizard' not in (r/'etc/lightdm/lightdm.conf').read_text(),
 'kiosk_autologin_ready':'autologin-user=dmr-screen' in (r/'etc/lightdm/lightdm.conf.d/80-dmr-kiosk.conf').read_text(),
 'ssh_enabled':(r/'etc/systemd/system/multi-user.target.wants/ssh.service').is_symlink(),
 'ssh_unique_keys_enabled':(r/'etc/systemd/system/multi-user.target.wants/dmr-ssh-hostkeys.service').is_symlink(),
 'lan_admin_enabled':'DMR_ALLOW_LAN_ADMIN=1' in (r/'etc/dmr-dashboard/environment').read_text(),
 'no_shared_machine_id':(r/'etc/machine-id').read_text().strip() in ('','uninitialized'),
 'no_ssh_host_keys':not list((r/'etc/ssh').glob('ssh_host_*_key')),
 'rpc_services_masked':all((r/'etc/systemd/system'/u).is_symlink() and os.readlink(r/'etc/systemd/system'/u)=='/dev/null' for u in ['rpcbind.service','rpcbind.socket']),
 'remote_defaults_off':all(not list((r/'etc/systemd/system').glob('*.wants/'+u)) for u in ['tailscaled.service','dmr-cloudflared.service','ddclient.service','ssh.socket','wayvnc.service']),
 'code_owned_by_root':all(p.lstat().st_uid==0 for p in (r/'opt/dmr-dashboard').rglob('*')),
 'code_not_group_or_world_writable':all(not(p.stat().st_mode&0o022) for p in (r/'opt/dmr-dashboard').rglob('*'))}
assert all(checks.values()),checks
Path('/output/public-factory-checks.json').write_text(json.dumps(checks,indent=2)+'\n')
m=json.loads((r/'etc/dmr-image.json').read_text())
m['headless']={'system_user':'pi-star','web_admin':'created independently on first visit','ssh':'private LAN and Tailscale sources only; unique host keys at first boot'}
m['notes']=[n for n in m.get('notes',[]) if 'wizard' not in n.lower() and 'administrator setup' not in n.lower()]
m['revision']='v'+re.search(r'__version__ = "([^"]+)"',(r/'opt/dmr-dashboard/dmr_dashboard/__init__.py').read_text()).group(1)
m['finalized_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
clock=r/'var/lib/systemd/timesync/clock';assert clock.is_file();clock.touch()
m['clock_floor_utc']=datetime.datetime.fromtimestamp(clock.stat().st_mtime,datetime.timezone.utc).isoformat()
m['application_sha256']={str(p.relative_to(r/'opt/dmr-dashboard')):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((r/'opt/dmr-dashboard').rglob('*')) if p.is_file() and '__pycache__' not in str(p)}
count=re.search(r'Ran (\d+) tests',Path('/output/rootfs-tests.log').read_text()).group(1)
m['rootfs_tests']=count+' tests passed inside actual ARM64 image userspace'
(r/'etc/dmr-image.json').write_text(json.dumps(m,indent=2)+'\n')
Path('/output/image-manifest.json').write_text(json.dumps(m,indent=2)+'\n')
PY
sync
umount "$root/run" "$root/sys" "$root/proc"
umount -R "$root/dev"
umount "$root"
e2fsck -f -n "$loop"
echo 'Public preview revision prepared'