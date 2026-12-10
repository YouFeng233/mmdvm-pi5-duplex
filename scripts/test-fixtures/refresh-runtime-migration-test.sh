#!/bin/sh
# Only refresh code in a stopped, disposable clone with no remaining overlay.
set -eu
[ "${DMR_RUNTIME_VM_TEST:-}" = isolated ]
[ ! -e /image/runtime.qcow2 ]
[ -f /image/dmr-pi5-dev.img ] && [ ! -b /image/dmr-pi5-dev.img ]
set -- $(python3 -c 'import struct; b=open("/image/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" /image/dmr-pi5-dev.img)
trap 'umount "$root"; losetup -d "$loop"; rmdir "$root"' EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-runtime-migration-selftest-image" ]
[ -f "$root/etc/dmr-power-selftest-image" ]
grep -q '^Protocol=null$' "$root/etc/mmdvm-dmr/Host.ini"
[ ! -e "$root/var/lib/dmr-runtime-updates/state.json" ]
for name in runtime_bundle runtime_store runtime_lifecycle; do
 install -m 644 "/project/scripts/$name.py" "$root/usr/local/lib/dmr-runtime-migration/$name.py"
done
install -m 755 /project/scripts/test-fixtures/runtime-migration-guest.py "$root/usr/local/sbin/dmr-boot-selftest"
python3 - "$root" <<'ENDPY'
from pathlib import Path
import hashlib,json,sys
root=Path(sys.argv[1]);legacy=json.loads((root/'usr/local/lib/dmr-runtime-fixture/legacy-code.json').read_text())
assert all(hashlib.sha256((root/name).read_bytes()).hexdigest()==v for name,v in legacy['files_sha256'].items())
files=['usr/local/lib/dmr-runtime-migration/runtime_bundle.py','usr/local/lib/dmr-runtime-migration/runtime_store.py','usr/local/lib/dmr-runtime-migration/runtime_lifecycle.py','usr/local/sbin/dmr-boot-selftest']
value={'prepared_source_sha256':{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in files},'legacy_13_code_hashes_match':True,'recording_schema':json.loads((root/'usr/lib/dmr-updater/runtime.json').read_text())['recording_maintenance_schema']}
assert value['recording_schema']==0
sys.path.insert(0,'/project/scripts')
from runtime_store import RuntimeStore
inspection=RuntimeStore(root).inspect()
value['preserved_metadata_sha256']={name:hashlib.sha256(v['data']).hexdigest() for name,v in inspection['preserved'].items()}
assert set(inspection['preserved'])=={'factory-application.json'}
Path('/results/prepared-source-identity.json').write_text(json.dumps(value,indent=2));print(json.dumps(value))
ENDPY
sync