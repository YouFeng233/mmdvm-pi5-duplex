#!/bin/sh
# QEMU compatibility test only. The final Pi 5 hardware is not emulated.
set -eu
base=/image/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
if [ -e /results/test-overlay.qcow2 ]; then
 [ "${1:-}" = --resume ] || { echo 'Test overlay already exists' >&2; exit 1; }
else
 qemu-img create -f qcow2 -F raw -b "$base" /results/test-overlay.qcow2 16G
fi
# The SD frontend in our QEMU build writes without an explicit backend flush.
# Prefer completed-write durability: writeback can lose qcow2 mappings on SIGKILL
# even after the guest has fsynced. This still is not a physical TF power-cut test.
cache_mode=${DMR_QEMU_CACHE:-directsync}
case "$cache_mode" in writeback|writethrough|directsync) ;; *) echo 'Unsupported test cache mode' >&2; exit 1;; esac
printf 'DMR_QEMU_STORAGE_CACHE=%s\n' "$cache_mode"

debug_cmdline=''
if [ "${DMR_QEMU_DEBUG:-0}" = 1 ]; then
 debug_cmdline='systemd.debug_shell=ttyS0 8250.nr_uarts=1'
 set -- -serial unix:/tmp/dmr-debug.sock,server=on,wait=off
else
 set --
fi
qemu-system-aarch64 -M raspi4b -m 2G -smp 4 -accel tcg,thread=multi \
 -kernel /kernel/Image-v8 -dtb /kernel/qemu-raspi4-console.dtb -initrd /kernel/initramfs8 \
 -drive file=/results/test-overlay.qcow2,format=qcow2,if=sd,cache="$cache_mode" \
 -append "earlycon=pl011,mmio32,0xfe201000 keep_bootcon watchdog_disarm=0 console=ttyAMA1,115200 root=PARTUUID=d5cb41f0-02 rootfstype=ext4 rw rootwait systemd.unit=kernel-command-line.target systemd.wants=multi-user.target systemd.log_target=console systemd.show_status=yes systemd.mask=fstrim.timer systemd.mask=fstrim.service systemd.mask=hciuart.service systemd.mask=bluetooth.service systemd.mask=userconfig.service systemd.run=/usr/local/sbin/dmr-boot-selftest systemd.run_success_action=poweroff systemd.run_failure_action=poweroff systemd.journald.forward_to_console=1 $debug_cmdline" \
 -display none -serial stdio -monitor unix:/tmp/dmr-monitor.sock,server=on,wait=off -nic none "$@"
