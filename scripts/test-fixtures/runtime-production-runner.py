"""Run only an explicitly marked no-network disposable runtime migration clone."""
import json,os,subprocess
from pathlib import Path
if not (os.environ.get('DMR_RUNTIME_VM_TEST')=='isolated' and os.name=='posix'
        and set(os.listdir('/sys/class/net'))=={'lo'} and os.path.ismount('/image') and os.path.ismount('/seed')):
    raise SystemExit('Requires an explicitly marked disposable no-network runtime runner')
image='/image/production-dropin.qcow2'
assert not Path(image).exists()
subprocess.run(['qemu-img','create','-f','qcow2','-F','raw','-b','/image/production-dropin.img',image,'16G'],check=True)
kernel='/seed/power-test-cache/kernel/'
serial=Path('/results/runtime-serial.log')
cmd=['qemu-system-aarch64','-M','raspi4b','-m','2G','-smp','4','-accel','tcg,thread=multi','-kernel',kernel+'Image-v8','-dtb',kernel+'qemu-raspi4-console.dtb','-initrd',kernel+'initramfs8','-drive','file='+image+',format=qcow2,if=sd,cache=writeback','-append','earlycon=pl011,mmio32,0xfe201000 keep_bootcon watchdog_disarm=0 console=ttyAMA1,115200 root=PARTUUID=d5cb41f0-02 rootfstype=ext4 rw rootwait systemd.unit=kernel-command-line.target systemd.wants=multi-user.target systemd.log_target=console systemd.show_status=yes systemd.mask=fstrim.timer systemd.mask=fstrim.service systemd.mask=hciuart.service systemd.mask=bluetooth.service systemd.mask=userconfig.service dmr.runtime_migration_test=1 dmr.runtime_migration_recovery_test=1 dmr.runtime_production_test=1 systemd.run=/usr/local/sbin/dmr-boot-selftest systemd.journald.forward_to_console=1','-display','none','-serial','stdio','-monitor','none','-nic','none']
with serial.open('wb') as stream:result=subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,timeout=1800)
reports=[json.loads(line.split('DMR_RUNTIME_VM_SELFTEST=',1)[1]) for line in serial.read_text(errors='replace').splitlines() if 'DMR_RUNTIME_VM_SELFTEST=' in line]
report={'qemu_exit_code':result.returncode,'guest_report':reports[-1] if reports else None}
Path('/results/runtime-result.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
raise SystemExit(0 if result.returncode==0 and reports and reports[-1].get('passed') else 1)