#!/bin/sh
set -eu
[ "${DMR_RECORDING_VM_TEST:-}" = 1 ]
[ ! -e /image/maintenance.qcow2 ]
image=/image/dmr-pi5-dev.img
set -- $(python3 -c 'import struct; b=open("/image/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
trap 'umount "$root"; losetup -d "$loop"; rmdir "$root"' EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-recording-selftest-image" ]
grep -q '^Protocol=null$' "$root/etc/mmdvm-dmr/Host.ini"
install -m 644 /project/scripts/recording-boot-selftest.py "$root/usr/local/lib/dmr-recording-boot-helpers.py"
install -m 755 /project/scripts/test-fixtures/recording-maintenance-guest.py "$root/usr/local/sbin/dmr-boot-selftest"
install -m 644 /fixtures/build-result.json "$root/opt/dmr-dashboard/dmr_dashboard/vocoder/build-result.json"
sync
