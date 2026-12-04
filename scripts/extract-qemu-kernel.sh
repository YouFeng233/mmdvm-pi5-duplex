#!/bin/sh
# Extract the candidate's own kernel read-only; apply test-only DTB changes.
set -eu
image=/image/dmr-pi5-dev.img
[ -f "$image" ] && [ ! -b "$image" ]
[ ! -e /kernel/Image-v8 ]
set -- $(python3 -c 'import struct; b=open("/image/dmr-pi5-dev.img","rb").read(512); p=struct.unpack_from("<II",b,454); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --read-only --offset "$1" --sizelimit "$2" "$image")
trap 'umount "$root" 2>/dev/null || true; losetup -d "$loop"; rmdir "$root"' EXIT
mount -o ro "$loop" "$root"
cp "$root/kernel8.img" /kernel/kernel8.img
cp "$root/initramfs8" /kernel/initramfs8
cp "$root/bcm2711-rpi-4-b.dtb" /kernel/original-rpi4.dtb
cp /kernel/original-rpi4.dtb /kernel/qemu-raspi4-console.dtb
fdtput -t s /kernel/qemu-raspi4-console.dtb /soc/serial@7e201000/bluetooth status disabled
fdtput -t s /kernel/qemu-raspi4-console.dtb /soc/watchdog@7e100000 status okay
python3 - <<'PY'
from pathlib import Path
import gzip,hashlib,json,re
p=Path('/kernel');data=(p/'kernel8.img').read_bytes()
image=gzip.decompress(data) if data[:2]==b'\x1f\x8b' else data
assert image[56:60]==b'ARMd', 'Expected decompressed ARM64 Image'
(p/'Image-v8').write_bytes(image)
version=re.search(rb'Linux version ([^ \x00]+)',image).group(1).decode()
report={'kernel_version':version,'kernel_from_candidate_image':True,'production_dtb_changed':False,'test_only_changes':['disable emulated UART Bluetooth child','preserve PM/watchdog node; watchdog disabled only by disposable test overlay'],'sha256':{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(p.iterdir()) if f.is_file()}}
(p/'kernel-profile.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'kernel_version':version,'source':'candidate boot partition'}))
PY
