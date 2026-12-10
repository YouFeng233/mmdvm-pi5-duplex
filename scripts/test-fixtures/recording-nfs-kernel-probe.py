#!/usr/bin/python3
"""Explicit disposable QEMU USB-NFS prerequisite probe, not a Pi installer."""
import json,os,platform,socket,subprocess,sys,time
from pathlib import Path
checks={}
def require(name,value):
 checks[name]=bool(value)
 print('DMR_NFS_ARM_CHECK='+json.dumps({name:bool(value)}),flush=True)
 if not value:raise RuntimeError(name)
def command(*args,timeout=30):
 return subprocess.check_output(args,text=True,stderr=subprocess.STDOUT,timeout=timeout).strip()
def main():
 require('explicit_marked_arm64_nullcontroller_guest',os.geteuid()==0 and platform.machine()=='aarch64'
  and 'dmr.nfs_probe=1' in Path('/proc/cmdline').read_text()
  and all(Path('/etc/'+x).is_file() for x in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-recording-selftest-image','dmr-nfs-probe-image'))
  and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
 for module in ('usbnet','cdc_ether'):command('modprobe',module)
 def qemu_usb(p):
  device=(p/'device').resolve()
  for ancestor in (device,*device.parents):
   try:
    if (ancestor/'idVendor').read_text().strip()=='0525' and (ancestor/'idProduct').read_text().strip()=='a4a2' and (ancestor/'manufacturer').read_text().strip()=='QEMU':
     return True
   except FileNotFoundError:pass
  return False
 end=time.monotonic()+40;interfaces=[]
 while time.monotonic()<end:
  interfaces=[p.name for p in Path('/sys/class/net').iterdir() if qemu_usb(p)]
  if interfaces:break
  time.sleep(.3)
 require('expected_emulated_usb_nic_present',len(interfaces)==1)
 interface=interfaces[0]
 driver=(Path('/sys/class/net')/interface/'device/driver').resolve().name
 require('correct_emulated_usb_network_driver',driver in ('cdc_ether','rndis_host'))
 command('ip','link','set','dev',interface,'address','52:54:00:12:34:77')
 require('explicit_test_nic_mac_set',Path('/sys/class/net',interface,'address').read_text().strip()=='52:54:00:12:34:77')
 command('ip','link','set','dev',interface,'up')
 command('ip','address','replace','10.77.0.2/32','dev',interface)
 command('ip','route','replace','10.77.0.1/32','dev',interface,'src','10.77.0.2')
 routes=json.loads(command('ip','-j','route','show'))
 require('only_explicit_nfs_host_route_no_default',all(r.get('dst')!='default' for r in routes)
  and any(r.get('dst')=='10.77.0.1' and r.get('dev')==interface for r in routes))
 with socket.create_connection(('10.77.0.1',2049),timeout=8):pass
 require('isolated_nfs_tcp_service_reachable',True)
 target=Path('/mnt/nas/dmr-recordings');target.mkdir(parents=True,exist_ok=True)
 command('mount','-t','nfs','-o','vers=4.1,proto=tcp,port=2049,hard,timeo=10,retrans=1,retry=0','10.77.0.1:/dmr',str(target),timeout=50)
 mount=mounted_nfs(str(target),'10.77.0.1:/dmr')
 require('actual_arm64_kernel_nfs4_mount',mount['kind']=='nfs4')
 fd=os.open(target,os.O_RDONLY|os.O_DIRECTORY)
 try:_nfs_fd(fd,mount['id']);os.fsync(fd)
 finally:os.close(fd)
 require('arm64_statfs_abi_and_directory_fsync',True)
 data=b'isolated ARM64 kernel NFS probe'+bytes(4096)
 path=target/'kernel-root-probe.bin'
 with path.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
 require('root_kernel_nfs_readback_matches',path.read_bytes()==data)
 # Mirror the deployed unit's namespace/address-family restrictions; a kernel
 # NFS client must still work without userspace AF_INET socket permissions.
 code="from pathlib import Path; import os; p=Path('/mnt/nas/dmr-recordings/kernel-nobody-probe.bin'); f=p.open('xb'); f.write(b'nonroot sandbox NFS'); f.flush(); os.fsync(f.fileno()); f.close(); assert p.read_bytes()==b'nonroot sandbox NFS'"
 output=command('systemd-run','--wait','--pipe','--collect','--unit=dmr-nfs-kernel-probe',
  '-p','User=nobody','-p','Group=nogroup','-p','NoNewPrivileges=true','-p','ProtectSystem=full',
  '-p','ProtectHome=true','-p','PrivateTmp=true','-p','RestrictAddressFamilies=AF_UNIX AF_PACKET',
  '-p','RestrictSUIDSGID=true','/usr/bin/python3','-B','-c',code,timeout=60)
 require('nonroot_systemd_namespace_nfs_read_write',True)
 print('DMR_NFS_ARM_PROBE_SANDBOX='+output,flush=True)
 command('umount',str(target))
 require('unmounted_underlying_local_directory_empty',not list(target.iterdir()))
 return {'passed':all(checks.values()),'checks':checks,'kernel':platform.release(),'architecture':platform.machine(),
         'scope':'Real ARM64 kernel NFS mount and non-root systemd namespace prerequisite, not archive queue reboot or physical Pi RF',
         'archive_queue_reboot_tested':False,'netdata_masked_for_prerequisite_probe':True,'physical_hotspot_changed':False}
# Refuse before failure diagnostics, result writes or poweroff. Rejected
# unmarked machines must not enter guest-only cleanup.
if not (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
 and 'dmr.nfs_probe=1' in Path('/proc/cmdline').read_text()
 and all(Path('/etc/'+x).is_file() for x in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-recording-selftest-image','dmr-nfs-probe-image'))
 and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text()):
 raise SystemExit('Requires an explicitly marked disposable ARM64 NFS prerequisite guest')
sys.path.insert(0,'/opt/dmr-dashboard')
from dmr_dashboard.recording_nfs import mounted_nfs,_nfs_fd
try:report=main()
except Exception as error:
 report={'passed':False,'checks':checks,'error':type(error).__name__+': '+str(error)}
 for args in (('ip','-br','link'),('ip','-j','route'),('dmesg',)):
  try:print('DMR_NFS_ARM_DIAGNOSTIC='+command(*args)[-14000:],flush=True)
  except Exception:pass
Path('/var/lib/dmr-nfs-kernel-probe-result.json').write_text(json.dumps(report))
print('DMR_NFS_ARM_KERNEL_PROBE='+json.dumps(report),flush=True)
subprocess.run(['systemctl','poweroff','--no-block'],check=True)
