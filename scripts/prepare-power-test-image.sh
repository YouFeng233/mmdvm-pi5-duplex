#!/bin/sh
# Dedicated copied image for emulator power-management verification only.
set -eu
base=/image/dmr-pi5-dev.img
image=/output/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ ! -e "$image" ] || { echo 'Refusing overwrite' >&2; exit 1; }
cp --reflink=auto --sparse=always "$base" "$image"
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); assert b[510:]==b"\x55\xaa"; p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
cleanup() { umount "$root" 2>/dev/null || true; losetup -d "$loop"; rmdir "$root"; }
trap cleanup EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-image.json" ]
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import os
r=Path(os.environ['ROOT'])
for parent in ('etc/systemd','usr/lib/systemd'):
 for p in (r/parent).glob('system.conf*/*'):
  if p.is_file():
   for line in p.read_text(errors='replace').splitlines():
    if 'Watchdog' in line:print(str(p.relative_to(r))+': '+line)
PY
printf "TEST ONLY\n" > "$root/etc/dmr-power-selftest-image"
install -d -m 755 "$root/etc/systemd/system.conf.d"
cat > "$root/etc/systemd/system.conf.d/zzzz-dmr-qemu.conf" <<'EOF'
# QEMU power test only: its watchdog model resets immediately when armed.
[Manager]
RuntimeWatchdogSec=0
RuntimeWatchdogPreSec=0
RebootWatchdogSec=0
KExecWatchdogSec=0
EOF
sync