#!/bin/sh
# Finalize upgrade provenance in the candidate file, never a physical device.
set -eu
image=/output/dmr-pi5-dev.img
[ -f "$image" ] && [ ! -b "$image" ]
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); a=[struct.unpack_from("<II",b,454+i*16) for i in range(2)]; print(a[0][0]*512,a[0][1]*512,a[1][0]*512,a[1][1]*512)')
root=$(mktemp -d);bootloop='';rootloop=''
cleanup() {
 umount "$root/boot/firmware" 2>/dev/null || true
 umount "$root" 2>/dev/null || true
 [ -z "$rootloop" ] || losetup -d "$rootloop"
 [ -z "$bootloop" ] || losetup -d "$bootloop"
 rmdir "$root"
}
trap cleanup EXIT INT TERM
bootloop=$(losetup --find --show --read-only --offset "$1" --sizelimit "$2" "$image")
rootloop=$(losetup --find --show --offset "$3" --sizelimit "$4" "$image")
mount "$rootloop" "$root"
mount -o ro "$bootloop" "$root/boot/firmware"
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import datetime,gzip,json,os,re
r=Path(os.environ['ROOT']);assert (r/'etc/dmr-headless-image').exists()
checks=json.loads(Path('/output/public-factory-checks.json').read_text());assert all(checks.values())
assert not list((r/'etc/ssh').glob('ssh_host_*_key'))
assert (r/'etc/machine-id').read_text().strip()==''
report=json.loads(Path('/output/upgrade/upgrade-verification.json').read_text())
versions={}
for f in ['kernel8.img','kernel_2712.img']:
 data=(r/'boot/firmware'/f).read_bytes();data=gzip.decompress(data) if data[:2]==b'\x1f\x8b' else data
 versions[f]=re.search(rb'Linux version ([^ \x00]+)',data).group(1).decode()
report['boot_kernel_versions']=versions
Path('/output/upgrade/upgrade-verification.json').write_text(json.dumps(report,indent=2)+'\n')
m=json.loads((r/'etc/dmr-image.json').read_text());m['system_upgrade']=report;m['finalized_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
(r/'etc/dmr-image.json').write_text(json.dumps(m,indent=2)+'\n')
Path('/output/image-manifest.json').write_text(json.dumps(m,indent=2)+'\n')
p=r/'usr/share/doc/dmr-dashboard/upgrade-verification.json';p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'changes':report['changed_package_count'],'kernel_versions':versions,'remaining_upgrades':report['remaining_upgrades']}))
PY
sync
umount "$root/boot/firmware"
umount "$root"
e2fsck -f -n "$rootloop"
