#!/bin/sh
# Real guest reboot on a disposable overlay, no physical UART or external NIC.
set -eu
base=/image/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ ! -e /results/power-overlay.qcow2 ]
qemu-img create -f qcow2 -F raw -b "$base" /results/power-overlay.qcow2 16G
exec qemu-system-aarch64 -M raspi4b -m 2G -smp 4 -accel tcg,thread=multi \
 -kernel /kernel/Image-v8 -dtb /kernel/qemu-raspi4-console.dtb -initrd /kernel/initramfs8 \
 -drive file=/results/power-overlay.qcow2,format=qcow2,if=sd,cache=directsync \
 -append "earlycon=pl011,mmio32,0xfe201000 keep_bootcon watchdog_disarm=0 console=ttyAMA1,115200 root=PARTUUID=d5cb41f0-02 rootfstype=ext4 rw rootwait systemd.unit=kernel-command-line.target systemd.wants=multi-user.target systemd.log_target=console systemd.show_status=yes systemd.mask=fstrim.timer systemd.mask=fstrim.service systemd.mask=hciuart.service systemd.mask=bluetooth.service systemd.mask=userconfig.service systemd.run=/usr/local/sbin/dmr-boot-selftest systemd.journald.forward_to_console=1" \
 -display none -serial stdio -monitor unix:/tmp/dmr-monitor.sock,server=on,wait=off -nic none
