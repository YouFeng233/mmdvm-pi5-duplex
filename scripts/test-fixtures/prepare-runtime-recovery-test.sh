#!/bin/sh
set -eu
[ "${DMR_RUNTIME_VM_TEST:-}" = isolated ]
[ ! -e /image/recovery.qcow2 ]
[ -f /image/runtime-recovery.img ] && [ ! -b /image/runtime-recovery.img ]
[ -f /image/runtime.qcow2 ] && [ -f /image/dmr-pi5-dev.img ]
original=$(mktemp -d)
root=$(mktemp -d)
set -- $(python3 -c 'import struct; b=open("/image/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
first=$(losetup --read-only --find --show --offset "$1" --sizelimit "$2" /image/dmr-pi5-dev.img)
mount -o ro,noload "$first" "$original"
set -- $(python3 -c 'import struct; b=open("/image/runtime-recovery.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
second=$(losetup --find --show --offset "$1" --sizelimit "$2" /image/runtime-recovery.img)
trap 'umount "$root"; losetup -d "$second"; umount "$original"; losetup -d "$first"; rmdir "$root" "$original"' EXIT INT TERM
mount "$second" "$root"
python3 -B /project/scripts/test-fixtures/prepare-runtime-recovery-root.py "$root" "$original"
for name in runtime_bundle runtime_store runtime_lifecycle; do
 install -m 644 "/project/scripts/$name.py" "$root/usr/local/lib/dmr-runtime-migration/$name.py"
done
install -m 755 /project/scripts/test-fixtures/runtime-recovery-guest.py "$root/usr/local/sbin/dmr-boot-selftest"
install -m 644 /project/scripts/test-fixtures/runtime-migration-guest.py "$root/usr/local/lib/dmr-runtime-fixture/full-migration-guest.py"
touch "$root/etc/dmr-runtime-recovery-selftest-image"
python3 - "$root" <<'ENDPY'
import hashlib,json,sys
from pathlib import Path
r=Path(sys.argv[1]);files=['usr/local/lib/dmr-runtime-migration/runtime_bundle.py','usr/local/lib/dmr-runtime-migration/runtime_store.py','usr/local/lib/dmr-runtime-migration/runtime_lifecycle.py','usr/local/sbin/dmr-boot-selftest','usr/local/lib/dmr-runtime-fixture/full-migration-guest.py']
value={'prepared_source_sha256':{n:hashlib.sha256((r/n).read_bytes()).hexdigest() for n in files},'failed_original_overlay_retained':True,'original_backing_modified':False}
Path('/results/prepared-source-identity.json').write_text(json.dumps(value,indent=2));print(json.dumps(value))
ENDPY
sync