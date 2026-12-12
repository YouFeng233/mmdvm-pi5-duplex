#!/bin/sh
# Run inside an isolated image-tools container with /images read-only,
# /project read-only, and /output writable. Never accepts a block device.
set -eu
base=/images/2026-12-02-raspios-trixie-arm64.img
output=/output/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ ! -e "$output" ] || { echo 'Output already exists; refusing to overwrite' >&2; exit 1; }
[ -f /project/build/arm64/MMDVM-Host ] && [ -f /project/build/arm64/DMRGateway ]
cp --reflink=auto --sparse=always "$base" "$output"
truncate -s 12G "$output"
# Only partition 2's length changes; preserve signature and partition UUIDs.
set -- $(python3 - <<'PY'
import struct
p='/output/dmr-pi5-dev.img'
with open(p,'r+b') as f:
 b=bytearray(f.read(512)); assert b[510:]==b'\x55\xaa'
 a=[struct.unpack_from('<II',b,446+i*16+8) for i in range(2)]
 assert b[450] in (0x0b,0x0c) and b[466]==0x83
 assert a[0][0] > 0 and a[1][0] >= sum(a[0])
 size=12*1024**3; sectors=size//512-a[1][0]
 struct.pack_into('<I',b,446+16+12,sectors)
 f.seek(0);f.write(b);f.flush()
 print(a[0][0]*512,a[0][1]*512,a[1][0]*512,sectors*512)
PY
)
root=$(mktemp -d /tmp/dmr-image.XXXXXX)
bootloop=''; rootloop=''
cleanup() {
 for path in run sys proc dev boot/firmware ''; do umount -R "$root${path:+/$path}" 2>/dev/null || true; done
 [ -z "$rootloop" ] || losetup -d "$rootloop"
 [ -z "$bootloop" ] || losetup -d "$bootloop"
 rmdir "$root" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
bootloop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$output")
rootloop=$(losetup --find --show --offset "$3" --sizelimit "$4" "$output")
e2fsck -f -y "$rootloop" || [ "$?" -eq 1 ]
resize2fs "$rootloop"
mount "$rootloop" "$root"
mount "$bootloop" "$root/boot/firmware"
mount --rbind /dev "$root/dev"
mount --make-rslave "$root/dev"
mount -t proc proc "$root/proc"
mount -t sysfs sysfs "$root/sys"
mount -t tmpfs tmpfs "$root/run"
cp -a "$root/etc/resolv.conf" "$root/etc/resolv.conf.dmr-original"
rm "$root/etc/resolv.conf"
cp /etc/resolv.conf "$root/etc/resolv.conf"
# Suppress service starts inside the offline root.
printf '#!/bin/sh\nexit 101\n' > "$root/usr/sbin/policy-rc.d"
chmod 755 "$root/usr/sbin/policy-rc.d"
mkdir -p "$root/opt/dmr-install"
cp -a /project/dashboard "$root/opt/dmr-install/"
cp -a /project/deploy "$root/opt/dmr-install/"
cp -a /project/build/arm64 "$root/opt/dmr-install/"
cp /project/scripts/install-rootfs.sh "$root/opt/dmr-install/"
cp /project/upstream.lock.json "$root/opt/dmr-install/"
install -d -m 755 "$root/opt/dmr-install/scripts" "$root/opt/dmr-install/patches"
cp -a /project/scripts/. "$root/opt/dmr-install/scripts/"
install -d -m 755 "$root/opt/dmr-install/vendor"
cp -a /project/vendor/oled-wheels "$root/opt/dmr-install/vendor/"
cp /project/patches/host-dmr-only.patch "$root/opt/dmr-install/patches/"
chroot "$root" /bin/sh /opt/dmr-install/install-rootfs.sh

# Optional research component. The factory image never registers a phone line.
if [ "${DMR_INCLUDE_SIP_LAB:-0}" = 1 ]; then
  python3 -B /project/labs/sip/stage.py --native /project/build/sip-arm64 \
    --out "$root/opt/dmr-sip-lab/current"
  (cd "$root/opt/dmr-sip-lab/current" && sha256sum --check --quiet SHA256SUMS)
  python3 -B /project/labs/sip/install_standby.py "$root"
  python3 - "$root/etc/dmr-image.json" <<'PY'
import json,sys
from pathlib import Path
path=Path(sys.argv[1])
manifest=json.loads(path.read_text())
manifest["sip_lab"]={"mode":"manual-selftest","auto_start":False,"rf_bridge":False,"standby_available":True}
path.write_text(json.dumps(manifest,indent=2)+"\n")
PY
fi
rm "$root/usr/sbin/policy-rc.d" "$root/etc/resolv.conf"
mv "$root/etc/resolv.conf.dmr-original" "$root/etc/resolv.conf"
chroot "$root" dpkg-query -W -f='${binary:Package}\t${Version}\t${Architecture}\n' > /output/packages.tsv
cp "$root/etc/dmr-image.json" /output/image-manifest.json
sync
printf 'Image prepared: %s\n' "$output"
