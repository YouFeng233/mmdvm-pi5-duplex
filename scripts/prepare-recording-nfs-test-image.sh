#!/bin/sh
# Disposable marked clone only; no production board, card or kernel changes.
set -eu
[ "$DMR_RECORDING_VM_TEST" = 1 ]
sh /project/scripts/prepare-recording-test-image.sh --fresh
image=/output/dmr-pi5-dev.img
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
trap 'umount "$root"; losetup -d "$loop"; rmdir "$root"' EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-recording-selftest-image" ]
install -m 755 /project/scripts/test-fixtures/recording-nfs-kernel-probe.py "$root/usr/local/sbin/dmr-boot-selftest"
touch "$root/etc/dmr-nfs-probe-image"
cp /image/power-test-cache/kernel/qemu-raspi4-console.dtb /output/nfs-kernel.dtb
fdtput -t s /output/nfs-kernel.dtb /soc/usb@7e980000 status okay
fdtput -t s /output/nfs-kernel.dtb /soc/usb@7e980000 dr_mode host
sync
