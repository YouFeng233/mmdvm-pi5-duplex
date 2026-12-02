#!/bin/sh
set -eu
image=/images/2026-12-02-raspios-trixie-arm64.img
[ -f "$image" ] && [ ! -b "$image" ]
set -- $(python3 -c 'import struct; f=open("/images/2026-12-02-raspios-trixie-arm64.img","rb"); b=f.read(512); assert b[510:]==b"\x55\xaa"; p=[struct.unpack_from("<II",b,446+i*16+8) for i in range(2)]; print(p[0][0]*512,p[0][1]*512,p[1][0]*512,p[1][1]*512)')
bootloop=$(losetup --find --show --read-only --offset "$1" --sizelimit "$2" "$image")
rootloop=$(losetup --find --show --read-only --offset "$3" --sizelimit "$4" "$image")
root=$(mktemp -d /tmp/dmr-audit.XXXXXX)
cleanup() { umount "$root/boot/firmware" 2>/dev/null || true; umount "$root" 2>/dev/null || true; losetup -d "$rootloop"; losetup -d "$bootloop"; rmdir "$root"; }
trap cleanup EXIT INT TERM
mount -o ro,noload "$rootloop" "$root"
mount -o ro "$bootloop" "$root/boot/firmware"
printf '\nOS\n'
cat "$root/etc/os-release"
printf '\nARCHITECTURE\n'
chroot "$root" /usr/bin/dpkg --print-architecture
printf '\nDESKTOP\n'
ls "$root/usr/share/wayland-sessions"
cat "$root/etc/lightdm/lightdm.conf"
printf '\nBOOT\n'
cat "$root/boot/firmware/cmdline.txt"
cat "$root/boot/firmware/config.txt"
printf '\nFIRST BOOT\n'
ls "$root/usr/lib/raspberrypi-sys-mods/"
printf '\nUSERS\n'
cut -d: -f1,3,6,7 "$root/etc/passwd"
printf '\nKERNELS\n'
ls "$root/lib/modules"
printf '\nSOURCES\n'
cat "$root/etc/apt/sources.list.d/raspi.sources" "$root/etc/apt/sources.list.d/debian.sources"
printf '\nFIRST-BOOT CONFIG\n'
find "$root/home/rpi-first-boot-wizard" "$root/etc/xdg/autostart" -maxdepth 3 -type f -name '*.desktop' -print
cat "$root/usr/lib/systemd/system/userconfig.service" 2>/dev/null || true
cat "$root/usr/lib/userconf-pi/userconf" 2>/dev/null || true
cat "$root/usr/share/wayland-sessions/rpd-labwc.desktop"
printf '\nUART OVERLAYS\n'
grep -A 15 '^Name:.*uart0-pi5' "$root/boot/firmware/overlays/README" || true

if [ -d /kernel-output ]; then
 cp "$root/boot/firmware/kernel8.img" "$root/boot/firmware/initramfs8" "$root/boot/firmware/bcm2711-rpi-4-b.dtb" /kernel-output/
fi

printf '\nINITRAMFS WATCHDOG\n'
grep -R -n -A 35 -B 5 'Disarming watchdog' "$root/usr/share/initramfs-tools" || true
