#!/bin/sh
set -eu
[ "${DMR_RUNTIME_VM_TEST:-}" = isolated ]
[ ! -e /image/production-dropin.img ]
[ ! -e /image/production-dropin.qcow2 ]
cp --sparse=always /image/continuation.img /image/production-dropin.img
set -- $(python3 -c 'import struct; b=open("/image/production-dropin.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" /image/production-dropin.img)
trap 'umount "$root"; losetup -d "$loop"; rmdir "$root"' EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-runtime-recovery-selftest-image" ]
grep -q '^Protocol=null$' "$root/etc/mmdvm-dmr/Host.ini"
python3 - "$root" <<'ENDPY'
import json,sys
from pathlib import Path
r=Path(sys.argv[1]);s=json.loads((r/'var/lib/dmr-runtime-updates/state.json').read_text());m=json.loads((r/'usr/lib/dmr-updater/runtime.json').read_text())
assert s['floor']==1 and s['job'] is None and m['recording_maintenance_schema']==0 and not (r/'var/lib/dmr-runtime-updates/management.json').exists()
assert not (r/'var/lib/dmr-runtime-updates/device.json').exists()
ENDPY
# Preserve the inherited lab helpers (including their bytecode) outside the
# strict production tool directory. This is an offline disposable clone only.
[ ! -e "$root/usr/local/lib/dmr-runtime-fixture/pre-production-tools" ]
mv "$root/usr/local/lib/dmr-runtime-migration" "$root/usr/local/lib/dmr-runtime-fixture/pre-production-tools"
install -d -m 755 "$root/usr/local/lib/dmr-runtime-migration"
for name in runtime_bundle runtime_store runtime_lifecycle runtime_device runtime_migrate; do
 install -m 644 "/project/scripts/$name.py" "$root/usr/local/lib/dmr-runtime-migration/$name.py"
done
install -m 755 /project/deploy/bin/dmr-runtime-migrate "$root/usr/local/sbin/dmr-runtime-migrate"
install -m 755 /project/scripts/test-fixtures/runtime-production-guest.py "$root/usr/local/sbin/dmr-boot-selftest"
install -m 644 /project/scripts/test-fixtures/runtime-migration-guest.py "$root/usr/local/lib/dmr-runtime-fixture/full-migration-guest.py"
touch "$root/etc/dmr-runtime-production-selftest-image"
sync
