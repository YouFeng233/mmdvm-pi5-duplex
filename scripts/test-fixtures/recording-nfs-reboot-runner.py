import fcntl,json,os,signal,socket,struct,subprocess,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
assert os.environ.get('DMR_NFS_VM_TEST')=='isolated' and set(os.listdir('/sys/class/net'))=={'lo'}
export=Path('/exports');assert os.path.ismount(export) and not list(export.iterdir())
os.chown(export,65534,65534);os.chmod(export,0o700)
Path('/run/ganesha').mkdir(exist_ok=True)
logs=Path('/results');server_log=(logs/'server.log').open('wb');serial=(logs/'serial.log').open('wb')
rpc=subprocess.Popen(['/usr/sbin/rpcbind','-f','-w'],stdout=server_log,stderr=subprocess.STDOUT)
time.sleep(.3)
server=subprocess.Popen(['/usr/bin/ganesha.nfsd','-F','-f','/project/scripts/test-fixtures/recording-nfs.conf','-L','STDERR'],stdout=server_log,stderr=subprocess.STDOUT)
time.sleep(.5)
assert server.poll() is None
overlay='/image/nfs-reboot.qcow2';assert not Path(overlay).exists()
subprocess.run(['qemu-img','create','-f','qcow2','-F','raw','-b','/image/dmr-pi5-dev.img',overlay,'16G'],check=True)
# Ephemeral TAP lives only in this network-none container, never bridged/NATed.
tap=os.open('/dev/net/tun',os.O_RDWR|os.O_CLOEXEC)
name=fcntl.ioctl(tap,0x400454ca,struct.pack('16sH22x',b'dmr-nfs-tap',0x0002|0x1000))[:16].split(bytes([0]))[0]
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as setup:
 for request,address in ((0x8916,'10.77.0.1'),(0x891c,'255.255.255.252')):
  fcntl.ioctl(setup.fileno(),request,struct.pack('16sH2s4s16s',name,socket.AF_INET,bytes(2),socket.inet_aton(address),bytes(16)))
 flags=struct.unpack_from('H',fcntl.ioctl(setup.fileno(),0x8913,struct.pack('16s24x',name)),16)[0]
 fcntl.ioctl(setup.fileno(),0x8914,struct.pack('16sH22x',name,flags|1))
assert set(os.listdir('/sys/class/net'))=={'lo',name.decode()}
paused=False;control_lock=threading.Lock()
class Control(BaseHTTPRequestHandler):
 def reply(self):
  global paused
  if self.client_address[0]!='10.77.0.2' or self.headers.get('X-DMR-VM-Test')!='isolated-nfs-queue-v1':
   self.send_error(403);return
  with control_lock:
   if self.command=='POST' and self.path in ('/pause','/resume'):
    desired=self.path=='/pause'
    if paused!=desired:
     os.kill(server.pid,signal.SIGSTOP if desired else signal.SIGCONT);paused=desired
   elif self.command!='GET' or self.path!='/state':
    self.send_error(404);return
   data=json.dumps({'paused':paused}).encode()
  self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
 do_GET=reply;do_POST=reply
 def log_message(self,*_):pass
control=ThreadingHTTPServer(('10.77.0.1',33001),Control)
control_thread=threading.Thread(target=control.serve_forever,daemon=True);control_thread.start()
kernel='/seed/power-test-cache/kernel/'
command=['qemu-system-aarch64','-M','raspi4b','-m','2G','-smp','4','-accel','tcg,thread=multi',
 '-kernel',kernel+'Image-v8','-dtb','/image/nfs-kernel.dtb','-initrd',kernel+'initramfs8',
 '-drive','file='+overlay+',format=qcow2,if=sd,cache=directsync',
 '-append','earlycon=pl011,mmio32,0xfe201000 keep_bootcon watchdog_disarm=0 console=ttyAMA1,115200 root=PARTUUID=d5cb41f0-02 rootfstype=ext4 rw rootwait systemd.unit=kernel-command-line.target systemd.wants=multi-user.target systemd.log_target=console systemd.show_status=yes systemd.mask=fstrim.timer systemd.mask=fstrim.service systemd.mask=hciuart.service systemd.mask=bluetooth.service systemd.mask=userconfig.service systemd.mask=NetworkManager.service systemd.mask=dhcpcd.service systemd.mask=systemd-networkd.service dmr.nfs_queue_test=1 module_blacklist=cdc_subset systemd.run=/usr/local/sbin/dmr-boot-selftest systemd.journald.forward_to_console=1',
 '-display','none','-serial','stdio','-monitor','unix:/tmp/nfs-monitor.sock,server=on,wait=off','-nic','none',
 '-netdev','tap,id=nfsnet,fd='+str(tap),'-device','usb-net,netdev=nfsnet,mac=52:54:00:12:34:77']
try:
 result=subprocess.run(command,stdout=serial,stderr=subprocess.STDOUT,pass_fds=(tap,))
 serial.flush()
 lines=(logs/'serial.log').read_text(errors='replace').splitlines()
 reports=[json.loads(line.split('DMR_NFS_QUEUE_VM_SELFTEST=',1)[1]) for line in lines if 'DMR_NFS_QUEUE_VM_SELFTEST=' in line]
 report={'qemu_exit_code':result.returncode,'guest_report':reports[-1] if reports else None}
 (logs/'result.json').write_text(json.dumps(report,indent=2))
 print(json.dumps(report),flush=True)
 raise SystemExit(0 if result.returncode==0 and reports and reports[-1].get('passed') else 1)
finally:
 if paused:os.kill(server.pid,signal.SIGCONT)
 control.shutdown();control.server_close();control_thread.join(timeout=3)
 for process in (server,rpc):
  process.terminate()
  try:process.wait(timeout=5)
  except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
 os.close(tap);serial.close();server_log.close()
