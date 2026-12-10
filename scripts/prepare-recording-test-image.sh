#!/bin/sh
# Explicit synthetic VM seed only; never a release or physical card.
set -eu
[ "$DMR_RECORDING_VM_TEST" = 1 ]
base=/image/dmr-pi5-dev.img
image=/output/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ -f /image/power-test-cache/baseline.json ]
case "$1" in
 --fresh) [ ! -e "$image" ]; cp --reflink=auto --sparse=always "$base" "$image" ;;
 --refresh-source) [ -f "$image" ] && [ ! -b "$image" ] ;;
 *) echo 'Choose --fresh or --refresh-source on this disposable clone only' >&2; exit 1 ;;
esac
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
trap 'umount "$root"; losetup -d "$loop"; rmdir "$root"' EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-ui-selftest-image" ]
[ -f "$root/etc/dmr-power-selftest-image" ]
grep -q '^Protocol=null$' "$root/etc/mmdvm-dmr/Host.ini"
cp -a /project/dashboard/dmr_dashboard/. "$root/opt/dmr-dashboard/dmr_dashboard/"
chown -R root:root "$root/opt/dmr-dashboard"
find "$root/opt/dmr-dashboard" -type d -exec chmod 755 {} +
find "$root/opt/dmr-dashboard" -type f -exec chmod 644 {} +
for name in MMDVM-Host DMRGateway; do chmod 755 "$root/opt/dmr-dashboard/dmr_dashboard/native/$name"; done
install -d -m 755 "$root/opt/dmr-dashboard/dmr_dashboard/vocoder" "$root/usr/local/lib/dmr-recording-test-data"
install -m 644 /fixtures/libdmr-audio.so "$root/opt/dmr-dashboard/dmr_dashboard/vocoder/libdmr-audio.so"
install -m 644 /fixtures/synthetic-voice.ambe "$root/usr/local/lib/dmr-recording-test-data/"
install -m 644 /project/scripts/test-fixtures/recording-signals.json "$root/usr/local/lib/dmr-recording-test-data/"
install -m 644 /project/scripts/install-recording-component.py "$root/usr/local/lib/dmr-install-recording-component.py"
install -m 644 /project/scripts/power-boot-selftest.py "$root/usr/local/lib/dmr-power-boot-helpers.py"
install -m 755 /project/scripts/recording-boot-selftest.py "$root/usr/local/sbin/dmr-boot-selftest"
for name in dmr-control dmr-dashboard dmr-system-reboot; do
 install -m 644 "/project/deploy/systemd/$name.service" "$root/etc/systemd/system/$name.service"
done
python3 -B /project/scripts/test-fixtures/refresh-recording-runtime.py "$root"
touch "$root/etc/dmr-recording-selftest-image"
sync
