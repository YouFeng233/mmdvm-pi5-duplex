#!/bin/sh
# Disposable source-overlay experiment; never a published image or live card.
set -eu
[ "$DMR_TEST_APP_OVERLAY" = 1 ]
case "$1" in
 --fresh) /bin/sh /project/scripts/prepare-gui-test-image.sh ;;
 --resume-component) [ -f /output/dmr-pi5-dev.img ] && [ ! -b /output/dmr-pi5-dev.img ] ;;
 *) echo 'Choose --fresh or --resume-component for this disposable test only' >&2; exit 1;;
esac
image=/output/dmr-pi5-dev.img
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
cleanup() {
 [ ! -e "$root/usr/sbin/policy-rc.d" ] || rm -f "$root/usr/sbin/policy-rc.d"
 if [ -e "$root/etc/resolv.conf.dmr-power-original" ] || [ -L "$root/etc/resolv.conf.dmr-power-original" ]; then
  rm -f "$root/etc/resolv.conf"; mv "$root/etc/resolv.conf.dmr-power-original" "$root/etc/resolv.conf"
 fi
 umount -R "$root" 2>/dev/null || true
 losetup -d "$loop"; rmdir "$root"
}
trap cleanup EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-ui-selftest-image" ]
touch "$root/etc/dmr-power-selftest-image"
mount --rbind /dev "$root/dev"; mount --make-rslave "$root/dev"
mount -t proc proc "$root/proc"
mount -t sysfs sysfs "$root/sys"
mount -t tmpfs tmpfs "$root/run"
cp -a "$root/etc/resolv.conf" "$root/etc/resolv.conf.dmr-power-original"
rm "$root/etc/resolv.conf"; cp /etc/resolv.conf "$root/etc/resolv.conf"
[ ! -e "$root/usr/sbin/policy-rc.d" ]
printf '#!/bin/sh\nexit 101\n' > "$root/usr/sbin/policy-rc.d"; chmod 755 "$root/usr/sbin/policy-rc.d"
install -d -m 755 "$root/opt/dmr-power-test-source/deploy/netdata" "$root/opt/dmr-power-test-source/scripts"
install -m 644 /project/deploy/netdata/* "$root/opt/dmr-power-test-source/deploy/netdata/"
install -m 755 /project/scripts/install-netdata.sh "$root/opt/dmr-power-test-source/scripts/"
chroot "$root" /usr/bin/env DMR_IMAGE_BUILD=1 /bin/sh /opt/dmr-power-test-source/scripts/install-netdata.sh
chroot "$root" /usr/bin/env PYTHONPATH=/opt/dmr-dashboard python3 -B - <<'PY'
from pathlib import Path
import grp,json,os
from dmr_dashboard.settings import DEFAULTS,render,oled_config
root=Path('/etc/mmdvm-dmr')
settings={**DEFAULTS,'callsign':'N0CALL','dmr_id':1000001,'network_enabled':False,'oled_model':'off','hotspot_password':''}
files=render(settings)
for name in ('Host.ini','Gateway.ini'):
 text=files[name]
 if name=='Host.ini':
  assert 'Protocol=uart' in text
  text=text.replace('Protocol=uart','Protocol=null')
 p=root/name;p.write_text(text);p.chmod(0o640);os.chown(p,0,grp.getgrnam('mmdvm').gr_gid)
(root/'settings.json').write_text(json.dumps(settings));(root/'settings.json').chmod(0o600)
(root/'configured').touch()
(root/'OLED.json').write_text(json.dumps(oled_config(settings)));(root/'OLED.json').chmod(0o640);os.chown(root/'OLED.json',0,grp.getgrnam('dmr-oled').gr_gid)
PY
chroot "$root" systemctl enable mmdvm-dmr-gateway.service mmdvm-dmr-host.service netdata.service
chroot "$root" systemctl disable dmr-ids-update.timer dmr-oled.service
install -m 755 /project/scripts/power-boot-selftest.py "$root/usr/local/sbin/dmr-boot-selftest"
sync
