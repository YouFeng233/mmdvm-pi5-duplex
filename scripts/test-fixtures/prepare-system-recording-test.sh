#!/bin/sh
set -eu
[ "${DMR_SYSTEM_RECORDING_TEST:-}" = isolated ]
[ ! -e /image/dmr-pi5-dev.img ]
[ ! -e /image/system.qcow2 ]
python3 -c 'import os; s=os.statvfs("/project"); assert s.f_bavail*s.f_frsize >= 15*1024**3, "At least 15 GiB host space is required before cloning"'
cp --sparse=always /source/continuation.img /image/dmr-pi5-dev.img
set -- $(python3 -c 'import struct; b=open("/image/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" /image/dmr-pi5-dev.img)
cleanup() {
  set +e
  if mountpoint -q "$root"; then
    umount "$root" || return
  fi
  losetup -d "$loop"
  rmdir "$root"
}
trap cleanup EXIT INT TERM
mount "$loop" "$root"
python3 -B /project/scripts/test-fixtures/prepare-system-recording-root.py "$root"
sync
