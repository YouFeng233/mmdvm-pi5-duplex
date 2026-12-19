#!/bin/sh
# Revise an existing factory-clean public image into a new file only.
set -eu
base=/image/dmr-pi5-dev.img
image=/output/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ -f /application-release/application.zip ] && [ ! -L /application-release/application.zip ] || { echo 'Readonly signed application release input required' >&2; exit 1; }
# Experimental cores require an explicit build choice and complete corresponding source.
privacy_args=''
source_args=''
case "${DMR_EXPERIMENTAL_RF_PRIVACY:-0}" in
 0) ;;
 1) privacy_args='--privacy-project /usr/share/doc/mmdvm-dmr/source'; source_args='--experimental-rf-privacy' ;;
 *) echo 'DMR_EXPERIMENTAL_RF_PRIVACY must be 0 or 1' >&2; exit 1 ;;
esac
python3 /project/scripts/verify-source-bundle.py /sources /project $source_args > /output/source-verification.json
[ ! -e "$image" ] || { echo 'Refusing overwrite' >&2; exit 1; }
cp --reflink=auto --sparse=always "$base" "$image"
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); assert b[510:]==b"\x55\xaa"; p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
cleanup() {
 for path in run sys proc dev boot/firmware ''; do umount -R "$root${path:+/$path}" 2>/dev/null || true; done
 losetup -d "$loop"; [ -z "${bootloop:-}" ] || losetup -d "$bootloop"; rmdir "$root"
}
trap cleanup EXIT INT TERM
mount "$loop" "$root"
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import os,json
r=Path(os.environ['ROOT'])
m=json.loads((r/'etc/dmr-image.json').read_text())
assert m['identity_seed'] is False, 'Only a public factory-clean base is permitted'
for p in ['var/lib/dmr-updates/uploads','var/lib/dmr-updates/system-plan.json','var/lib/dmr-updates/system-job.json','etc/dmr-caller-browser-selftest-image','usr/local/lib/dmr-caller-browser-selftest.py','usr/local/lib/dmr-caller-browser-states.json','etc/dmr-release-package-selftest-image','usr/local/lib/dmr-application-release-selftest.py','var/lib/dmr-release-package-selftest','etc/dmr-ui-overlay.json','etc/dmr-index-selftest-image','usr/local/lib/dmr-application-channel-selftest.py','etc/dmr-channel-selftest-image','usr/local/share/ca-certificates/dmr-channel-selftest.crt','etc/dmr-ui-selftest-image','etc/dmr-power-selftest-image','usr/local/bin/chromium','usr/local/lib/dmr-application-update-selftest.py','usr/local/lib/dmr-application-update-reboot-selftest.py','etc/dmr-reboot-selftest-image','var/lib/dmr-update-reboot-selftest','etc/systemd/system.conf.d/zzzz-dmr-qemu.conf','var/lib/dmr-dashboard/auth.sqlite','etc/mmdvm-dmr/settings.json','etc/mmdvm-dmr/configured','etc/mmdvm-dmr/Host.ini','etc/mmdvm-dmr/Gateway.ini','etc/mmdvm-dmr/OLED.json','etc/mmdvm-dmr/Fan.json','etc/mmdvm-dmr/WifiCountry.json','etc/cloudflared/token']:
 assert not (r/p).exists(),p
for p in ['etc/mmdvm-dmr/RFPrivacy.key','etc/mmdvm-dmr/Privacy.json','etc/mmdvm-dmr/.RFPrivacy.pending','var/lib/mmdvm-dmr/privacy','etc/dmr-privacy-systemd-selftest-image','opt/dmr-test','etc/systemd/system/mmdvm-dmr-host.service.d/privacy-test.conf','etc/systemd/system/dmr-control.service.d/privacy-test.conf']:
 assert not os.path.lexists(r/p),p
legacy=r/'usr/local/sbin/dmr-boot-selftest'
if os.path.lexists(legacy):
 assert legacy.is_file() and not legacy.is_symlink(), 'Unexpected legacy boot helper'
 assert legacy.read_bytes()==Path('/project/scripts/boot-selftest.py').read_bytes(), 'Unknown boot helper; refusing removal'
 legacy.unlink()
assert not list((r/'var/lib/dmr-ids').iterdir())
assert not list((r/'etc/NetworkManager/system-connections').glob('*.nmconnection')), 'User Wi-Fi profiles are not factory input'
PY
mount --rbind /dev "$root/dev"; mount --make-rslave "$root/dev"
mount -t proc proc "$root/proc"
mount -t sysfs sysfs "$root/sys"
mount -t tmpfs tmpfs "$root/run"
# Always mount this candidate's FAT partition: features need persistent Pi settings.
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,454); print(p[0]*512,p[1]*512)')
bootloop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
mount "$bootloop" "$root/boot/firmware"
cp -a "$root/etc/resolv.conf" "$root/etc/resolv.conf.dmr-upgrade-original"
rm "$root/etc/resolv.conf"
cp /etc/resolv.conf "$root/etc/resolv.conf"
[ ! -e "$root/usr/sbin/policy-rc.d" ] || { echo 'Unexpected existing service-start policy' >&2; exit 1; }
printf '#!/bin/sh\nexit 101\n' > "$root/usr/sbin/policy-rc.d"
chmod 755 "$root/usr/sbin/policy-rc.d"

# A reused clean image must not supply stale release authority absent from this source.
if [ -e "$root/opt/dmr-install/deploy/update-trust" ] || [ -L "$root/opt/dmr-install/deploy/update-trust" ]; then
 [ -d /project/deploy/update-trust ] && [ ! -L /project/deploy/update-trust ] || { echo 'Current source must explicitly provide existing release trust' >&2; exit 1; }
fi
cp -a /project/deploy/. "$root/opt/dmr-install/deploy/"
cp -a /project/dashboard/. "$root/opt/dmr-install/dashboard/"
cp -a /project/dashboard/dmr_dashboard/. "$root/opt/dmr-dashboard/dmr_dashboard/"
install -d -m 755 "$root/opt/dmr-install/scripts" "$root/opt/dmr-install/patches" "$root/opt/dmr-install/arm64"
cp -a /project/scripts/. "$root/opt/dmr-install/scripts/"
cp /project/patches/host-dmr-only.patch "$root/opt/dmr-install/patches/"
cp /project/upstream.lock.json "$root/opt/dmr-install/"
install -d -m 755 "$root/opt/dmr-install/vendor"
cp -a /project/vendor/oled-wheels "$root/opt/dmr-install/vendor/"
cp -a /project/build/arm64/. "$root/opt/dmr-install/arm64/"
install -d -m 755 "$root/usr/share/doc/mmdvm-dmr/source"
cp -a /sources/. "$root/usr/share/doc/mmdvm-dmr/source/"
chown -R root:root "$root/opt/dmr-dashboard" "$root/opt/dmr-install"
find "$root/opt/dmr-dashboard" "$root/opt/dmr-install" -type d -exec chmod 755 {} +
find "$root/opt/dmr-dashboard" "$root/opt/dmr-install" -type f -exec chmod 644 {} +
DMR_IMAGE_BUILD=1 python3 -B /project/scripts/install-update-runtime.py --root "$root" --source /project/dashboard/dmr_dashboard --deploy /project/deploy --transition-factory-channel
chroot "$root" /usr/bin/env DMR_IMAGE_BUILD=1 python3 /opt/dmr-install/scripts/install-core.py --artifacts /opt/dmr-install/arm64 --lock /opt/dmr-install/upstream.lock.json --patch /opt/dmr-install/patches/host-dmr-only.patch --destination /usr/local/bin $privacy_args > /output/core-build.json
if [ "${DMR_EXPERIMENTAL_RF_PRIVACY:-0}" = 1 ]; then
 chroot "$root" /usr/local/bin/MMDVM-Host --capabilities > /output/core-capabilities.json
 python3 -c 'import json; a=json.load(open("/output/core-capabilities.json")); b=json.load(open("/output/core-build.json")); assert a==b["capabilities"], "Installed Host runtime capabilities differ from verified build"'
fi
chroot "$root" /usr/bin/env DMR_IMAGE_BUILD=1 /bin/sh /opt/dmr-install/scripts/install-appliance-features.sh
if [ "${DMR_UPGRADE_PACKAGES:-0}" = 1 ]; then
 install -m 755 /project/scripts/upgrade-rootfs.sh "$root/run/dmr-upgrade-rootfs"
 chroot "$root" /usr/bin/env DMR_IMAGE_BUILD=1 /bin/sh /run/dmr-upgrade-rootfs
 cp -a "$root/run/dmr-upgrade" /output/upgrade
fi
rm "$root/usr/sbin/policy-rc.d" "$root/etc/resolv.conf"
mv "$root/etc/resolv.conf.dmr-upgrade-original" "$root/etc/resolv.conf"
chroot "$root" dpkg-query -W -f='${binary:Package}\t${Version}\t${Architecture}\n' > /output/packages.tsv
install -m 755 /project/deploy/kiosk/dmr-kiosk "$root/usr/local/bin/dmr-kiosk"
install -m 755 /project/scripts/inspect-device.py "$root/usr/local/bin/dmr-inspect"
install -m 644 /project/deploy/systemd/00-dmr-defaults.preset "$root/etc/systemd/system-preset/"
install -m 755 /project/deploy/kiosk/dmr-desktop-setup "$root/usr/local/sbin/dmr-desktop-setup"
install -m 755 /project/deploy/headless-setup "$root/usr/local/sbin/dmr-headless-setup"
install -m 644 /project/deploy/systemd/dmr-ssh-hostkeys.service \
 /project/deploy/systemd/dmr-control.service /project/deploy/systemd/dmr-cloudflared.service "$root/etc/systemd/system/"
install -d -m 0750 "$root/etc/cloudflared"
chroot "$root" systemctl preset dmr-cloudflared.service
chroot "$root" /usr/local/sbin/dmr-headless-setup
for unit in rpcbind.service rpcbind.socket nfs-client.target nfs-blkmap.service; do
 if [ -e "$root/usr/lib/systemd/system/$unit" ]; then chroot "$root" systemctl disable "$unit"; fi
done
chroot "$root" systemctl mask rpcbind.service rpcbind.socket
PYTHONPATH=/project/dashboard DMR_IMAGE_BUILD=1 python3 -B /project/scripts/install-factory-application.py --root "$root" --source /project/dashboard/dmr_dashboard --deploy "$root/opt/dmr-install/deploy" --archive /application-release/application.zip > /output/application-release-verification.json
chroot "$root" /usr/bin/env PYTHONPATH=/opt/dmr-dashboard /opt/dmr-oled-venv/bin/python3 -B -m unittest discover -s /opt/dmr-install/dashboard/tests -v > /output/rootfs-tests.log 2>&1
PYTHONPATH=/project/dashboard DMR_IMAGE_BUILD=1 python3 -B /project/scripts/install-factory-application.py --root "$root" --source /project/dashboard/dmr_dashboard --deploy "$root/opt/dmr-install/deploy" --archive /application-release/application.zip --verify-only > /output/application-release-verification.json
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import os,json,hashlib,datetime,re
r=Path(os.environ['ROOT'])
import sys
sys.path.insert(0,'/project/scripts')
from image_paths import core_path
checks={
 'peripheral_services_enabled':all((r/'etc/systemd/system/multi-user.target.wants'/(name+'.service')).is_symlink() for name in ('dmr-oled','dmr-fan','dmr-wifi-country')),
 'pinned_oled_runtime':json.loads((r/'opt/dmr-oled-venv/dmr-runtime.json').read_text())['versions']=={'luma.oled':'3.16.0','luma.core':'2.6.0'},
 'oled_runtime_service':'ExecStart=/opt/dmr-oled-venv/bin/python3' in (r/'etc/systemd/system/dmr-oled.service').read_text(),
 'oled_service_account':any(line.startswith('dmr-oled:') for line in (r/'etc/passwd').read_text().splitlines()),
 'i2c_boot_enabled':'dtparam=i2c_arm=on' in (r/'boot/firmware/config.txt').read_text(),
 'fan_boot_profile':'dtparam=fan_temp3=50000' in (r/'boot/firmware/config.txt').read_text(),
 'read_only_update_plan_installed':(r/'usr/local/sbin/dmr-update-plan').read_bytes()==(r/'opt/dmr-install/scripts/plan-device-update.py').read_bytes() and bool((r/'usr/local/sbin/dmr-update-plan').stat().st_mode&0o100),
 'managed_core_layout':all((r/'usr/local/bin'/name).is_symlink() and os.readlink(r/'usr/local/bin'/name)=='/opt/dmr-dashboard/dmr_dashboard/native/'+name for name in ('MMDVM-Host','DMRGateway')),
 'system_update_units_present':all((r/'etc/systemd/system'/name).is_file() for name in ('dmr-system-plan.service','dmr-system-update@.service','dmr-system-reboot.service')) and (r/'usr/local/sbin/dmr-system-update').is_file(),
 'no_upload_or_system_history':all(not os.path.lexists(r/'var/lib/dmr-updates'/name) for name in ('uploads','system-job.json','system-plan.json')),
 'native_boot_recovery_ordered':all('Requires=dmr-app-recover.service' in (r/'etc/systemd/system'/name).read_text() and 'After=dmr-app-recover.service' in (r/'etc/systemd/system'/name).read_text() for name in ('mmdvm-dmr-host.service','mmdvm-dmr-gateway.service')),
 'current_core_binaries':all(hashlib.sha256(core_path(r,item['binary']).read_bytes()).hexdigest()==item['sha256'] for item in json.loads(Path('/output/core-build.json').read_text())['projects'].values()),
 'no_wifi_profiles':not list((r/'etc/NetworkManager/system-connections').glob('*.nmconnection')),
 'no_peripheral_settings':all(not (r/'etc/mmdvm-dmr'/name).exists() for name in ('OLED.json','Fan.json','WifiCountry.json')),
 'no_radio_ini_credentials':all(not (r/'etc/mmdvm-dmr'/name).exists() for name in ('Host.ini','Gateway.ini')),
 'no_identity_database':not list((r/'var/lib/dmr-ids').iterdir()),
 'no_auth_database':not (r/'var/lib/dmr-dashboard/auth.sqlite').exists(),
 'no_dmr_settings':not (r/'etc/mmdvm-dmr/settings.json').exists(),
 'no_rf_privacy_material':all(not os.path.lexists(r/p) for p in ['etc/mmdvm-dmr/RFPrivacy.key','etc/mmdvm-dmr/Privacy.json','etc/mmdvm-dmr/.RFPrivacy.pending','var/lib/mmdvm-dmr/privacy']),
 'no_privacy_test_hooks':all(not os.path.lexists(r/p) for p in ['etc/dmr-privacy-systemd-selftest-image','opt/dmr-test','usr/local/sbin/dmr-boot-selftest','etc/systemd/system/mmdvm-dmr-host.service.d/privacy-test.conf','etc/systemd/system/dmr-control.service.d/privacy-test.conf']),
 'no_configured_marker':not (r/'etc/mmdvm-dmr/configured').exists(),
 'no_tunnel_token':not (r/'etc/cloudflared/token').exists(),
 'cloudflare_starts_only_after_binding':(r/'usr/bin/cloudflared').is_file()
     and (r/'etc/systemd/system/multi-user.target.wants/dmr-cloudflared.service').is_symlink()
     and 'ConditionPathExists=/etc/cloudflared/token' in (r/'etc/systemd/system/dmr-cloudflared.service').read_text(),
 'no_test_diagnostics':all(not (r/p).exists() for p in ['etc/dmr-caller-browser-selftest-image','usr/local/lib/dmr-caller-browser-selftest.py','usr/local/lib/dmr-caller-browser-states.json','etc/dmr-release-package-selftest-image','usr/local/lib/dmr-application-release-selftest.py','var/lib/dmr-release-package-selftest','etc/dmr-ui-overlay.json','etc/dmr-index-selftest-image','usr/local/lib/dmr-application-channel-selftest.py','etc/dmr-channel-selftest-image','usr/local/share/ca-certificates/dmr-channel-selftest.crt','etc/dmr-ui-selftest-image','etc/dmr-power-selftest-image','usr/local/bin/chromium','usr/local/lib/dmr-application-update-selftest.py','usr/local/lib/dmr-application-update-reboot-selftest.py','etc/dmr-reboot-selftest-image','var/lib/dmr-update-reboot-selftest','etc/systemd/system.conf.d/zzzz-dmr-qemu.conf']),
 'headless_account_ready':any(line.startswith('pi-star:x:1000:') and line.endswith(':/home/pi-star:/bin/bash') for line in (r/'etc/passwd').read_text().splitlines()),
 'os_wizard_disabled':not (r/'etc/xdg/autostart/piwiz.desktop').exists() and 'autologin-user=rpi-first-boot-wizard' not in (r/'etc/lightdm/lightdm.conf').read_text(),
 'kiosk_autologin_ready':'autologin-user=dmr-screen' in (r/'etc/lightdm/lightdm.conf.d/80-dmr-kiosk.conf').read_text(),
 'ssh_enabled':(r/'etc/systemd/system/multi-user.target.wants/ssh.service').is_symlink(),
 'ssh_unique_keys_enabled':(r/'etc/systemd/system/multi-user.target.wants/dmr-ssh-hostkeys.service').is_symlink(),
 'lan_admin_enabled':'DMR_ALLOW_LAN_ADMIN=1' in (r/'etc/dmr-dashboard/environment').read_text(),
 'no_shared_machine_id':(r/'etc/machine-id').read_text().strip() in ('','uninitialized'),
 'no_ssh_host_keys':not list((r/'etc/ssh').glob('ssh_host_*_key')),
 'rpc_services_masked':all((r/'etc/systemd/system'/u).is_symlink() and os.readlink(r/'etc/systemd/system'/u)=='/dev/null' for u in ['rpcbind.service','rpcbind.socket']),
 'remote_defaults_off':all(not list((r/'etc/systemd/system').glob('*.wants/'+u)) for u in ['tailscaled.service','ddclient.service','ssh.socket','wayvnc.service']),
 'code_owned_by_root':all(p.lstat().st_uid==0 for p in (r/'opt/dmr-dashboard').rglob('*')),
 'code_not_group_or_world_writable':all(not(p.stat().st_mode&0o022) for p in (r/'opt/dmr-dashboard').rglob('*'))}
assert all(checks.values()),checks
Path('/output/public-factory-checks.json').write_text(json.dumps(checks,indent=2)+'\n')
m=json.loads((r/'etc/dmr-image.json').read_text())
m['build']=json.loads(Path('/output/core-build.json').read_text())
m['upstreams']=json.loads((r/'opt/dmr-install/upstream.lock.json').read_text())
m['headless']={'system_user':'pi-star','web_admin':'created independently on first visit','ssh':'private LAN and Tailscale sources only; unique host keys at first boot'}
m['notes']=[n for n in m.get('notes',[]) if 'wizard' not in n.lower() and 'administrator setup' not in n.lower()]
if (r/'run/dmr-upgrade/upgrade-verification.json').exists():
 m['system_upgrade']=json.loads((r/'run/dmr-upgrade/upgrade-verification.json').read_text())
m['revision']='v'+re.search(r'__version__ = "([^"]+)"',(r/'opt/dmr-dashboard/dmr_dashboard/__init__.py').read_text()).group(1)
m['application_release']=json.loads(Path('/output/application-release-verification.json').read_text())
m['finalized_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
clock=r/'var/lib/systemd/timesync/clock';assert clock.is_file();clock.touch()
m['clock_floor_utc']=datetime.datetime.fromtimestamp(clock.stat().st_mtime,datetime.timezone.utc).isoformat()
m['application_sha256']={str(p.relative_to(r/'opt/dmr-dashboard')):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((r/'opt/dmr-dashboard').rglob('*')) if p.is_file() and '__pycache__' not in str(p)}
count=re.search(r'Ran (\d+) tests',Path('/output/rootfs-tests.log').read_text()).group(1)
m['oled_runtime']=json.loads((r/'opt/dmr-oled-venv/dmr-runtime.json').read_text())
m['rootfs_tests']=count+' tests passed inside actual ARM64 image userspace'
(r/'etc/dmr-image.json').write_text(json.dumps(m,indent=2)+'\n')
Path('/output/image-manifest.json').write_text(json.dumps(m,indent=2)+'\n')
PY
# Execute the public planning entry point directly; it must not create bytecode.
chroot "$root" /usr/local/sbin/dmr-update-plan > /output/update-readiness.json
python3 - <<'CHECK_PLAN'
import json
r=json.load(open('/output/update-readiness.json'))
a=r['application_update']
assert r['read_only'] and not r['update_applied'] and r['application_version']==json.load(open('/output/application-release-verification.json'))['version']
assert a['implemented'] is True and a['runtime_ready'] and a['trust_ready'] and a['channel_ready']
assert a['service_readiness_checked'] is False and a['can_install'] is None
CHECK_PLAN
[ ! -d "$root/opt/dmr-dashboard/dmr_dashboard/__pycache__" ]
PYTHONPATH=/project/dashboard DMR_IMAGE_BUILD=1 python3 -B /project/scripts/install-factory-application.py --root "$root" --source /project/dashboard/dmr_dashboard --deploy "$root/opt/dmr-install/deploy" --archive /application-release/application.zip --verify-only > /output/application-release-verification.json
sync
umount "$root/run" "$root/sys" "$root/proc"
umount -R "$root/dev"
if [ -n "${bootloop:-}" ]; then umount "$root/boot/firmware"; fi
umount "$root"
e2fsck -f -n "$loop"
echo 'Public preview revision prepared'
