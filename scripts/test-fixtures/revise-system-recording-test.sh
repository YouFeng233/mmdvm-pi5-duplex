#!/bin/sh
set -eu
[ "${DMR_SYSTEM_RECORDING_TEST:-}" = isolated ]
python3 -c 'import json; r=json.load(open("/previous/kernel-result.json")); assert r["passed"] is False and 1<=len(r["boots"])<=2 and all(b["qemu_exit_code"]==0 for b in r["boots"]) and r["boots"][-1]["result"]["passed"] is False'
set -- $(python3 -c 'import struct; b=open("/image/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" /image/dmr-pi5-dev.img)
cleanup() {
  set +e
  if mountpoint -q "$root"; then umount "$root" || return; fi
  losetup -d "$loop"
  rmdir "$root"
}
trap cleanup EXIT INT TERM
mount "$loop" "$root"
python3 -B /project/scripts/test-fixtures/revise-system-recording-root.py "$root"
sync
rm -- /image/system.qcow2
