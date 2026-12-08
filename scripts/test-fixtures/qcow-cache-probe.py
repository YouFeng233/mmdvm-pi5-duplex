#!/usr/bin/env python3
"""Disposable QEMU block-cache characterization; never a hardware power-cut test."""
import json,os,select,subprocess,time
from pathlib import Path
assert os.environ.get('DMR_CACHE_PROBE')=='1' and Path('/.dockerenv').exists()
root=Path('/probe');assert root.is_dir() and root.is_mount() and not root.is_symlink() and not any(root.iterdir())
offset=6*1024**3;length=65536
cases=[]
for name,mode,flush in [('writeback-no-flush','writeback',False),('writeback-with-flush','writeback',True),('directsync-no-flush','directsync',False)]:
 image=root/(name+'.qcow2');assert not image.exists()
 subprocess.run(['qemu-img','create','-f','qcow2',str(image),'16G'],check=True,capture_output=True)
 commands=[f'write -P 0x5a {offset} {length}']+(['flush'] if flush else [])+[f'read -P 0x5a {offset} {length}','sleep 60000']
 arguments=['stdbuf','-oL','-eL','qemu-io','-t',mode,'-f','qcow2',str(image)]
 for command in commands:arguments.extend(['-c',command])
 process=subprocess.Popen(arguments,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,bufsize=0)
 captured=b'';deadline=time.monotonic()+15
 try:
  while b'read 65536/65536 bytes' not in captured:
   if time.monotonic()>deadline:raise RuntimeError('acknowledgement_timeout:'+captured.decode(errors='replace')[-300:])
   if process.poll() is not None:raise RuntimeError('probe_process_exited')
   ready,_,_=select.select([process.stdout],[],[],.2)
   if ready:captured+=os.read(process.stdout.fileno(),65536)
  assert b'Pattern verification failed' not in captured and b'not found' not in captured
  time.sleep(.1);process.kill();exit_code=process.wait(timeout=5)
 finally:
  if process.poll() is None:process.kill();process.wait(timeout=5)
 check=subprocess.run(['qemu-io','-r','-f','qcow2','-c',f'read -P 0x5a {offset} {length}',str(image)],capture_output=True,text=True)
 retained=check.returncode==0 and 'Pattern verification failed' not in check.stdout+check.stderr
 mapping=json.loads(subprocess.check_output(['qemu-img','map','--output=json','--start-offset='+str(offset),'--max-length='+str(length),str(image)]))
 cases.append({'name':name,'cache_mode':mode,'explicit_flush_before_kill':flush,'write_and_read_acknowledged_before_kill':True,'process_exit':exit_code,'pattern_retained_after_sigkill':retained,'independent_read_exit':check.returncode,'mapping':mapping,'physical_file_bytes':image.stat().st_size})
expected=[False,True,True]
assert [case['pattern_retained_after_sigkill'] for case in cases]==expected,'Cache characterization changed; inspect before using this test as evidence'
report={'schema':1,'expected_outcomes_observed':True,'scope':'Synthetic qcow2 block cache experiment, no guest OS or updater and no physical storage claims','qemu_io_version':subprocess.check_output(['qemu-io','--version'],text=True).splitlines()[0],'virtual_disk_bytes':16*1024**3,'write_offset':offset,'write_bytes':length,'cases':cases}
(root/'cache-probe.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
