"""Run only the uniquely marked prepared launcher overlay, for two boots."""
import json,os,subprocess
from pathlib import Path
if not (os.name=='posix' and os.environ.get('DMR_LAUNCHER_TEST')=='isolated'
        and set(os.listdir('/sys/class/net'))=={'lo'} and all(os.path.ismount(p) for p in ('/image','/source','/seed'))):
    raise SystemExit('Requires an explicitly marked disposable no-network launcher runner')
image=Path('/image/launcher.qcow2')
assert image.is_file() and not Path('/results/kernel-result.json').exists()
info=json.loads(subprocess.check_output(['qemu-img','info','--output=json',str(image)],text=True))
assert info['format']=='qcow2' and info['backing-filename']=='/source/continuation.img'
kernel='/seed/power-test-cache/kernel/'
append='earlycon=pl011,mmio32,0xfe201000 keep_bootcon watchdog_disarm=0 console=ttyAMA1,115200 root=PARTUUID=d5cb41f0-02 rootfstype=ext4 rw rootwait systemd.unit=kernel-command-line.target systemd.wants=multi-user.target systemd.log_target=console systemd.show_status=yes systemd.mask=fstrim.timer systemd.mask=fstrim.service systemd.mask=hciuart.service systemd.mask=bluetooth.service systemd.mask=userconfig.service systemd.mask=apt-daily.service systemd.mask=apt-daily-upgrade.service systemd.mask=apt-daily.timer systemd.mask=apt-daily-upgrade.timer dmr.launcher_test=1 systemd.run=/usr/local/sbin/dmr-boot-selftest systemd.journald.forward_to_console=1'
cmd=['qemu-system-aarch64','-M','raspi4b','-m','2G','-smp','4','-accel','tcg,thread=multi','-kernel',kernel+'Image-v8','-dtb',kernel+'qemu-raspi4-console.dtb','-initrd',kernel+'initramfs8','-drive','file='+str(image)+',format=qcow2,if=sd,cache=writeback','-append',append,'-display','none','-serial','stdio','-monitor','none','-nic','none']
reports=[]
for boot in (1,2):
    log=Path('/results/kernel-'+str(boot)+'.log')
    with log.open('wb') as out:exitcode=subprocess.run(cmd,stdout=out,stderr=subprocess.STDOUT,timeout=1800).returncode
    lines=log.read_text(errors='replace').splitlines()
    results=[json.loads(x.split('DMR_LAUNCHER_RESULT=',1)[1]) for x in lines if 'DMR_LAUNCHER_RESULT=' in x]
    checkpoints=[json.loads(x.split('DMR_LAUNCHER_CHECKPOINT=',1)[1]) for x in lines if 'DMR_LAUNCHER_CHECKPOINT=' in x]
    reports.append({'boot':boot,'qemu_exit_code':exitcode,'result':results[-1] if results else None,'checkpoint':checkpoints[-1] if checkpoints else None})
    if exitcode or results:break
    if not checkpoints or not checkpoints[-1].get('awaiting_second_boot'):break
passed=len(reports)==2 and reports[-1]['qemu_exit_code']==0 and reports[-1]['result'] is not None and reports[-1]['result'].get('passed') is True
report={'passed':passed,'boots':reports}
Path('/results/kernel-result.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report));raise SystemExit(0 if passed else 1)
