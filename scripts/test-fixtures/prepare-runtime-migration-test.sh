#!/bin/sh
# Disposable NIC-less runtime migration image, never a physical card or release.
set -eu
[ "${DMR_RUNTIME_VM_TEST:-}" = isolated ]
[ -f /seed/dmr-pi5-dev.img ] && [ ! -b /seed/dmr-pi5-dev.img ]
[ -f /seed/power-test-cache/baseline.json ]
[ -d /legacy/usr/lib/dmr-updater ]
[ ! -e /image/dmr-pi5-dev.img ] && [ ! -e /image/runtime.qcow2 ]
cp --reflink=auto --sparse=always /seed/dmr-pi5-dev.img /image/dmr-pi5-dev.img
set -- $(python3 -c 'import struct; b=open("/image/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" /image/dmr-pi5-dev.img)
trap 'umount "$root"; losetup -d "$loop"; rmdir "$root"' EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-ui-selftest-image" ] && [ -f "$root/etc/dmr-power-selftest-image" ]
grep -q '^Protocol=null$' "$root/etc/mmdvm-dmr/Host.ini"
[ ! -e "$root/etc/systemd/system/dmr-recording.service" ]
[ ! -e "$root/usr/lib/tmpfiles.d/dmr-recording.conf" ]
cp -a /project/dashboard/dmr_dashboard/. "$root/opt/dmr-dashboard/dmr_dashboard/"
chown -R root:root "$root/opt/dmr-dashboard"
find "$root/opt/dmr-dashboard" -type d -exec chmod 755 {} +
find "$root/opt/dmr-dashboard" -type f -exec chmod 644 {} +
for name in MMDVM-Host DMRGateway; do chmod 755 "$root/opt/dmr-dashboard/dmr_dashboard/native/$name"; done
install -d -m 755 "$root/usr/local/lib/dmr-runtime-migration" "$root/usr/local/lib/dmr-runtime-fixture"
for name in runtime_bundle runtime_store runtime_lifecycle; do
 install -m 644 "/project/scripts/$name.py" "$root/usr/local/lib/dmr-runtime-migration/$name.py"
done
install -m 755 /project/scripts/test-fixtures/runtime-migration-guest.py "$root/usr/local/sbin/dmr-boot-selftest"
for name in dmr-control dmr-dashboard; do install -m 644 "/project/deploy/systemd/$name.service" "$root/etc/systemd/system/$name.service"; done
python3 -B /project/scripts/test-fixtures/prepare-runtime-migration-root.py "$root"
sync