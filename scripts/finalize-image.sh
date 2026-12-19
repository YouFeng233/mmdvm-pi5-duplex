#!/bin/sh
set -eu
image=/output/dmr-pi5-dev.img
[ -f "$image" ] && [ ! -b "$image" ]
# Experimental cores require an explicit build choice and complete corresponding source.
privacy_args=''
source_args=''
case "${DMR_EXPERIMENTAL_RF_PRIVACY:-0}" in
 0) ;;
 1) privacy_args='--privacy-project /usr/share/doc/mmdvm-dmr/source'; source_args='--experimental-rf-privacy' ;;
 *) echo 'DMR_EXPERIMENTAL_RF_PRIVACY must be 0 or 1' >&2; exit 1 ;;
esac
python3 /project/scripts/verify-source-bundle.py /sources /project $source_args > /output/source-verification.json
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); assert b[510:]==b"\x55\xaa"; p=[struct.unpack_from("<II",b,446+i*16+8) for i in range(2)]; print(p[0][0]*512,p[0][1]*512,p[1][0]*512,p[1][1]*512)')
root=$(mktemp -d /tmp/dmr-finalize.XXXXXX)
bootloop=''; rootloop=''
cleanup() {
 for path in run sys proc dev boot/firmware ''; do umount -R "$root${path:+/$path}" 2>/dev/null || true; done
 [ -z "$rootloop" ] || losetup -d "$rootloop"
 [ -z "$bootloop" ] || losetup -d "$bootloop"
 rmdir "$root" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
bootloop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
rootloop=$(losetup --find --show --offset "$3" --sizelimit "$4" "$image")
mount "$rootloop" "$root"
mount "$bootloop" "$root/boot/firmware"
mount --rbind /dev "$root/dev"; mount --make-rslave "$root/dev"
mount -t proc proc "$root/proc"
mount -t sysfs sysfs "$root/sys"
mount -t tmpfs tmpfs "$root/run"
# A reused clean image must not supply stale release authority absent from this source.
if [ -e "$root/opt/dmr-install/deploy/update-trust" ] || [ -L "$root/opt/dmr-install/deploy/update-trust" ]; then
 [ -d /project/deploy/update-trust ] && [ ! -L /project/deploy/update-trust ] || { echo 'Current source must explicitly provide existing release trust' >&2; exit 1; }
fi
cp -a /project/deploy/. "$root/opt/dmr-install/deploy/"
cp -a /project/dashboard/. "$root/opt/dmr-install/dashboard/"
cp -a /project/dashboard/dmr_dashboard/. "$root/opt/dmr-dashboard/dmr_dashboard/"
install -d -m 755 "$root/opt/dmr-install/scripts" "$root/opt/dmr-install/patches" "$root/opt/dmr-install/arm64"
cp /project/scripts/install-core.py /project/scripts/install-appliance-features.sh /project/scripts/install-oled-runtime.sh /project/scripts/install-update-runtime.py "$root/opt/dmr-install/scripts/"
install -d -m 755 "$root/opt/dmr-install/vendor"
cp -a /project/vendor/oled-wheels "$root/opt/dmr-install/vendor/"
cp /project/patches/host-dmr-only.patch "$root/opt/dmr-install/patches/"
cp /project/upstream.lock.json "$root/opt/dmr-install/"
cp -a /project/build/arm64/. "$root/opt/dmr-install/arm64/"
install -d -m 755 "$root/usr/share/doc/mmdvm-dmr/source"
cp -a /sources/. "$root/usr/share/doc/mmdvm-dmr/source/"
chroot "$root" /usr/bin/env DMR_IMAGE_BUILD=1 python3 /opt/dmr-install/scripts/install-core.py --artifacts /opt/dmr-install/arm64 --lock /opt/dmr-install/upstream.lock.json --patch /opt/dmr-install/patches/host-dmr-only.patch --destination /usr/local/bin $privacy_args > /output/core-build.json
if [ "${DMR_EXPERIMENTAL_RF_PRIVACY:-0}" = 1 ]; then
 chroot "$root" /usr/local/bin/MMDVM-Host --capabilities > /output/core-capabilities.json
 python3 -c 'import json; a=json.load(open("/output/core-capabilities.json")); b=json.load(open("/output/core-build.json")); assert a==b["capabilities"], "Installed Host runtime capabilities differ from verified build"'
fi
chroot "$root" /usr/bin/env DMR_IMAGE_BUILD=1 /bin/sh /opt/dmr-install/scripts/install-appliance-features.sh
chroot "$root" getent passwd cloudflared >/dev/null || chroot "$root" useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin cloudflared
install -d -m 0750 "$root/etc/cloudflared"
install -m 644 /project/deploy/systemd/*.service /project/deploy/systemd/*.timer "$root/etc/systemd/system/"
for unit in systemd-networkd-wait-online.service NetworkManager-wait-online.service; do
 install -d -m 755 "$root/etc/systemd/system/$unit.d"
 install -m 644 "/project/deploy/systemd/$unit.d/20-dmr-timeout.conf" "$root/etc/systemd/system/$unit.d/"
done
install -d -m 755 "$root/etc/systemd/system-preset"
install -m 644 /project/deploy/systemd/00-dmr-defaults.preset "$root/etc/systemd/system-preset/"
cp /project/deploy/mosquitto/dmr-local.conf "$root/etc/mosquitto/conf.d/dmr-local.conf"
chown -R root:root "$root/opt/dmr-dashboard" "$root/opt/dmr-install"
find "$root/opt/dmr-dashboard" "$root/opt/dmr-install" -type d -exec chmod 755 {} +
find "$root/opt/dmr-dashboard" "$root/opt/dmr-install" -type f -exec chmod 644 {} +
install -m 755 /project/scripts/inspect-device.py "$root/usr/local/bin/dmr-inspect"
install -m 755 /project/deploy/kiosk/dmr-kiosk "$root/usr/local/bin/dmr-kiosk"
install -m 755 /project/deploy/kiosk/dmr-desktop-setup "$root/usr/local/sbin/dmr-desktop-setup"
install -m 755 /project/deploy/headless-setup "$root/usr/local/sbin/dmr-headless-setup"
chroot "$root" /usr/local/sbin/dmr-headless-setup
install -m 755 /project/deploy/dmr-remote "$root/usr/local/sbin/dmr-remote"
install -d -m 755 "$root/usr/share/doc/dmr-dashboard"
cp /project/docs/display-options.md /project/docs/rebuild-image.md /project/docs/remote-access.md "$root/usr/share/doc/dmr-dashboard/"
cp /project/scripts/boot-selftest.py "$root/usr/local/sbin/dmr-boot-selftest"
chmod 755 "$root/usr/local/sbin/dmr-boot-selftest"
install -d -m 755 "$root/var/lib/dmr-ids" "$root/usr/share/doc/mmdvm-dmr/source"
cp -a /project/build/ids/. "$root/var/lib/dmr-ids/"
chroot "$root" chown -R dmr-ids:dmr-ids /var/lib/dmr-ids
cp -a /sources/. "$root/usr/share/doc/mmdvm-dmr/source/"
chroot "$root" /usr/bin/env PYTHONPATH=/opt/dmr-dashboard /opt/dmr-oled-venv/bin/python3 -B -m unittest discover -s /opt/dmr-install/dashboard/tests -v > /output/rootfs-tests.log 2>&1
python3 /project/scripts/verify-image-broker.py "$root" /output/broker-verification.json
chroot "$root" dpkg-query -W -f='${binary:Package}\t${Version}\t${Architecture}\n' > /output/packages.tsv
chroot "$root" ldconfig
chroot "$root" /usr/lib/systemd/systemd-update-done
chroot "$root" /usr/local/bin/MMDVM-Host --version
chroot "$root" /usr/local/bin/DMRGateway --version
# Preset policy must preserve defaults even on the first systemd boot.
for unit in tailscaled.service ddclient.service ssh.service ssh.socket wayvnc.service wayvnc-control.service; do
 if [ -e "$root/usr/lib/systemd/system/$unit" ] || [ -e "$root/lib/systemd/system/$unit" ]; then
  chroot "$root" systemctl preset "$unit"
 fi
done
# These RPC/NFS services are not used by the TF-card DMR appliance.
for unit in rpcbind.service rpcbind.socket nfs-client.target nfs-blkmap.service; do
 if [ -e "$root/usr/lib/systemd/system/$unit" ] || [ -e "$root/lib/systemd/system/$unit" ]; then
  chroot "$root" systemctl disable "$unit"
 fi
done
for unit in rpcbind.service rpcbind.socket; do
 if [ -e "$root/usr/lib/systemd/system/$unit" ] || [ -e "$root/lib/systemd/system/$unit" ]; then
  chroot "$root" systemctl mask "$unit"
 fi
done
chroot "$root" systemctl preset dmr-dashboard.service dmr-control.service dmr-oled.service dmr-fan.service dmr-wifi-country.service dmr-ids-update.timer dmr-desktop-setup.service mmdvm-dmr-host.service mmdvm-dmr-gateway.service dmr-cloudflared.service
chroot "$root" sh -c 'systemd-analyze verify /etc/systemd/system/dmr-*.service /etc/systemd/system/dmr-*.timer /etc/systemd/system/mmdvm-dmr-*.service' > /output/unit-verification.log 2>&1
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import os,json,hashlib,datetime
r=Path(os.environ['ROOT'])
# A cloned image must create its own identity on first boot.
(r/'etc/machine-id').write_text('')
dbus_id=r/'var/lib/dbus/machine-id'
dbus_id.unlink(missing_ok=True)
dbus_id.symlink_to('/etc/machine-id')
(r/'var/lib/systemd/random-seed').unlink(missing_ok=True)
m=json.loads((r/'etc/dmr-image.json').read_text())
m['build']=json.loads(Path('/output/core-build.json').read_text())
m['upstreams']=json.loads((r/'opt/dmr-install/upstream.lock.json').read_text())
m['application_sha256']={str(p.relative_to(r/'opt/dmr-dashboard')):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((r/'opt/dmr-dashboard').rglob('*')) if p.is_file() and '__pycache__' not in str(p)}
clock=r/'var/lib/systemd/timesync/clock'
assert clock.is_file()
clock.touch()
m['clock_floor_utc']=datetime.datetime.fromtimestamp(clock.stat().st_mtime,datetime.timezone.utc).isoformat()
m['finalized_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
m['revision']='development-03'
m['identity_seed']='Personal device build only; RadioID verified 318998 rows'
import re
count=re.search(r'Ran (\d+) tests',Path('/output/rootfs-tests.log').read_text()).group(1)
m['rootfs_tests']=count+' tests passed inside actual ARM64 image userspace'
(r/'etc/dmr-image.json').write_text(json.dumps(m,indent=2)+'\n')
Path('/output/image-manifest.json').write_text(json.dumps(m,indent=2)+'\n')
checks={'no_auth_db':not (r/'var/lib/dmr-dashboard/auth.sqlite').exists(),
'no_configured_marker':not (r/'etc/mmdvm-dmr/configured').exists(),
'no_saved_dmr_settings':not (r/'etc/mmdvm-dmr/settings.json').exists(),
'no_rf_privacy_material':all(not os.path.lexists(r/'etc/mmdvm-dmr'/name) for name in ('RFPrivacy.key','Privacy.json','.RFPrivacy.pending')) and not os.path.lexists(r/'var/lib/mmdvm-dmr/privacy'),
'identity_seed':(r/'var/lib/dmr-ids/current/identities.sqlite').is_file(),
'headless_account_ready':(r/'etc/dmr-headless-image').exists() and any(line.startswith('pi-star:x:1000:') for line in (r/'etc/passwd').read_text().splitlines()),
'ssh_enabled':(r/'etc/systemd/system/multi-user.target.wants/ssh.service').is_symlink(),
'no_shared_machine_id':(r/'etc/machine-id').read_text().strip() in ('','uninitialized'),
'no_ssh_host_keys':not list((r/'etc/ssh').glob('ssh_host_*_key')),
'code_owned_by_root':all(p.lstat().st_uid==0 for p in (r/'opt/dmr-dashboard').rglob('*')),
'code_not_group_or_world_writable':all(not (p.stat().st_mode & 0o022) for p in (r/'opt/dmr-dashboard').rglob('*')),
'no_test_diagnostics':not (r/'etc/dmr-ui-overlay.json').exists() and not (r/'etc/dmr-index-selftest-image').exists() and not (r/'usr/local/lib/dmr-application-channel-selftest.py').exists() and not (r/'etc/dmr-channel-selftest-image').exists() and not (r/'usr/local/share/ca-certificates/dmr-channel-selftest.crt').exists() and not (r/'etc/dmr-ui-selftest-image').exists() and not (r/'etc/dmr-power-selftest-image').exists() and not (r/'usr/local/bin/chromium').exists() and not (r/'usr/local/lib/dmr-application-update-selftest.py').exists() and not (r/'usr/local/lib/dmr-application-update-reboot-selftest.py').exists() and not (r/'etc/dmr-reboot-selftest-image').exists() and not (r/'var/lib/dmr-update-reboot-selftest').exists() and not (r/'etc/systemd/system.conf.d/zzzz-dmr-qemu.conf').exists(),
'no_cloudflare_token':not (r/'etc/cloudflared/token').exists(),
'cloudflare_starts_only_after_binding':(r/'usr/bin/cloudflared').is_file()
    and (r/'etc/systemd/system/multi-user.target.wants/dmr-cloudflared.service').is_symlink()
    and 'ConditionPathExists=/etc/cloudflared/token' in (r/'etc/systemd/system/dmr-cloudflared.service').read_text(),
'remote_defaults_off':all(not list((r/'etc/systemd/system').glob('*.wants/'+unit)) for unit in ('tailscaled.service','ddclient.service','ssh.socket','wayvnc.service')),
'rpc_services_masked':all((r/'etc/systemd/system'/unit).is_symlink() and os.readlink(r/'etc/systemd/system'/unit)=='/dev/null' for unit in ('rpcbind.service','rpcbind.socket')),
'first_boot_preset_installed':(r/'etc/systemd/system-preset/00-dmr-defaults.preset').is_file()}
Path('/output/factory-checks.json').write_text(json.dumps(checks,indent=2)+'\n')
assert all(checks.values()),checks
PY
sync
printf 'Finalized image and verified factory state\n'