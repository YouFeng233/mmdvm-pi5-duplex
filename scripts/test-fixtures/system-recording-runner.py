"""Run only a marked NIC-less system-recording test image, at most two boots."""
import json,os,subprocess
from pathlib import Path
if not (os.name=='posix' and os.environ.get('DMR_SYSTEM_RECORDING_TEST')=='isolated'
        and set(os.listdir('/sys/class/net'))=={'lo'} and os.path.ismount('/image') and os.path.ismount('/seed')):
    raise SystemExit('Requires an explicitly marked disposable no-network system recording runner')
image=Path('/image/system.qcow2')
assert not image.exists()
subprocess.run(['qemu-img','create','-f','qcow2','-F','raw','-b','/image/dmr-pi5-dev.img',str(image),'16G'],check=True)
kernel='/seed/power-test-cache/kernel/'
append='earlycon=pl011,mmio32,0xfe201000 keep_bootcon watchdog_disarm=0 console=ttyAMA1,115200 root=PARTUUID=d5cb41f0-02 rootfstype=ext4 rw rootwait systemd.unit=kernel-command-line.target systemd.wants=multi-user.target systemd.log_target=console systemd.show_status=yes systemd.mask=fstrim.timer systemd.mask=fstrim.service systemd.mask=hciuart.service systemd.mask=bluetooth.service systemd.mask=userconfig.service systemd.mask=nginx.service dmr.system_recording_test=1 systemd.run=/usr/local/sbin/dmr-boot-selftest systemd.journald.forward_to_console=1'
cmd=['qemu-system-aarch64','-M','raspi4b','-m','2G','-smp','4','-accel','tcg,thread=multi','-kernel',kernel+'Image-v8','-dtb',kernel+'qemu-raspi4-console.dtb','-initrd',kernel+'initramfs8','-drive','file='+str(image)+',format=qcow2,if=sd,cache=writeback','-append',append,'-display','none','-serial','stdio','-monitor','none','-nic','none']
reports=[]
for boot in (1,2):
    serial=Path('/results/kernel-'+str(boot)+'.log')
    with serial.open('wb') as stream:code=subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,timeout=1800).returncode
    lines=serial.read_text(errors='replace').splitlines()
    final=[json.loads(s.split('DMR_SYSTEM_RECORDING_RESULT=',1)[1]) for s in lines if 'DMR_SYSTEM_RECORDING_RESULT=' in s]
    checkpoint=[json.loads(s.split('DMR_SYSTEM_RECORDING_CHECKPOINT=',1)[1]) for s in lines if 'DMR_SYSTEM_RECORDING_CHECKPOINT=' in s]
    reports.append({'boot':boot,'qemu_exit_code':code,'result':final[-1] if final else None,'checkpoint':checkpoint[-1] if checkpoint else None})
    if code or final:break
    if not checkpoint or not checkpoint[-1].get('awaiting_second_boot'):break
result={'boots':reports,'passed':len(reports)==2 and reports[-1]['qemu_exit_code']==0 and reports[-1]['result'] is not None and reports[-1]['result'].get('passed') is True}
Path('/results/kernel-result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
raise SystemExit(0 if result['passed'] else 1)
