#!/bin/sh
# Explicit synthetic clone; never modify a live card.
set -eu
[ "$DMR_RECORDING_VM_TEST" = 1 ]
sh /project/scripts/prepare-recording-nfs-test-image.sh
image=/output/dmr-pi5-dev.img
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
trap 'umount "$root"; losetup -d "$loop"; rmdir "$root"' EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-nfs-probe-image" ]
install -m 755 /project/scripts/test-fixtures/recording-nfs-reboot-guest.py "$root/usr/local/sbin/dmr-boot-selftest"
python3 - "$root/usr/local/sbin/dmr-boot-selftest" <<'ENDPY'
from pathlib import Path
import sys
p=Path(sys.argv[1]);data=p.read_bytes().replace(bytes([13,10]),bytes([10]))
assert data.startswith(b'#!/usr/bin/python3'+bytes([10]))
compile(data,str(p),'exec')
p.write_bytes(data)
ENDPY
touch "$root/etc/dmr-nfs-queue-selftest-image"
sync
