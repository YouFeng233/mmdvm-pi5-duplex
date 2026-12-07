#!/usr/bin/env python3
"""Actual experimental Host/Gateway -> private PTY wire privacy verification."""
import argparse,hashlib,importlib.util,json,os,platform,shutil,struct,subprocess,tarfile,tempfile,time
from datetime import datetime,timezone
from pathlib import Path
P=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('rf_forwarding',P/'scripts/test-rf-forwarding.py');rf=importlib.util.module_from_spec(spec);spec.loader.exec_module(rf)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source-bundle',type=Path,required=True);p.add_argument('--binaries',type=Path,required=True);p.add_argument('--baseline-binaries',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
a.output.parent.mkdir(parents=True,exist_ok=True);a.output.unlink(missing_ok=True)
assert {x.name for x in Path('/sys/class/net').iterdir()}=={'lo'},'Requires Docker --network none'
build=json.loads((a.binaries/'build-result.json').read_text());old=json.loads((a.baseline_binaries/'build-result.json').read_text())
assert build['experimental_rf_privacy'] and build['privacy_patch_sha256']==sha(P/'patches/host-rf-privacy-experimental.patch')
for name,digest in build['native_sha256'].items():assert sha(P/name)==digest,name
for directory,record in ((a.binaries,build),(a.baseline_binaries,old)):
 for key in ('host','gateway'):assert sha(directory/record['projects'][key]['binary'])==record['projects'][key]['sha256']
assert json.loads(subprocess.check_output([str(a.binaries/'MMDVM-Host'),'--capabilities'],text=True))==build['capabilities']
expected=json.loads((P/'vendor/radiofoundry-ambe/signalling-reference.json').read_text())
archive=a.source_bundle/('host-'+expected['host_commit']+'.tar.gz');assert sha(archive)==expected['host_archive_sha256']
with tempfile.TemporaryDirectory() as temp:
 root=Path(temp)
 with tarfile.open(archive) as t:t.extractall(root,filter='data')
 host=next(x for x in root.iterdir() if x.is_dir());subprocess.run(['git','apply',str(P/'patches/host-dmr-only.patch')],cwd=host,check=True)
 includes=['-I'+str(host),'-I'+str(P/'native/rf-privacy'),'-I'+str(P/'vendor/radiofoundry-ambe')];objects=[]
 for n,name in enumerate(['DMRFullLC','DMRLC','DMRSlotType','DMRCSBK','BPTC19696','Hamming','RS129','Golay2087','CRC','Sync','Utils','DMREMB','DMREmbeddedData','QR1676']):
  obj=root/(str(n)+'.o');objects.append(str(obj));subprocess.run(['g++','-std=c++17','-O0',*includes,'-c',str(host/(name+'.cpp')),'-o',str(obj)],check=True)
 fec=root/'fec.o';subprocess.run(['gcc','-O2','-c',str(P/'vendor/radiofoundry-ambe/ambeFec.c'),'-o',str(fec)],check=True)
 encoder=root/'encoder';inspector=root/'inspector';shim=root/'pty.so'
 subprocess.run(['g++','-std=c++17','-O0',*includes,str(P/'scripts/test-fixtures/dmr-frame-encoder.cpp'),*objects,'-o',str(encoder)],check=True)
 subprocess.run(['g++','-std=c++17','-O0',*includes,str(P/'scripts/test-fixtures/privacy-wire-inspector.cpp'),str(P/'native/rf-privacy/BurstCipher.cpp'),str(fec),*objects,'-lcrypto','-o',str(inspector)],check=True)
 subprocess.run(['gcc','-shared','-fPIC',str(P/'scripts/test-fixtures/pty-modem-lines.c'),'-ldl','-o',str(shim)],check=True)
 def inspect(lines):
  if not lines:return []
  result=subprocess.run([str(inspector)],input='\n'.join(lines)+'\n',text=True,capture_output=True)
  assert result.returncode==0,(result.returncode,result.stderr,lines[:2])
  rows=[json.loads(x) for x in result.stdout.splitlines()];assert len(rows)==len(lines);return rows
 def raw_frames(board,slot):return [f[4:37] for f in board if f[2]==(0x18 if slot==1 else 0x1a)]
 class Radio(rf.Scenario):
  def __init__(self,name,binaries,mode=None,status='missing',shared=None):
   self.key_status=status;self.mode_setting=mode;self.shared=shared;self.stream=0
   target=root/name
   def config(kind,text):
    if kind=='Host' and mode is not None:
     key=target/'RFPrivacy.key';state=shared if shared is not None else target/'privacy'
     if status!='missing':
      key.write_bytes((b'BADKEY00' if status=='format' else b'DMRAES1\n')+b'\x01'+bytes(range(32)))
      key.chmod(0o644 if status=='permissions' else 0o600)
      if status=='symlink':
       actual=target/'actual-key';key.rename(actual);key.symlink_to(actual)
     if status=='state-permissions':state.mkdir(mode=0o755)
     text=text.replace('[DMR]\n','[DMR]\nPrivacyEnable='+str(mode)+'\nPrivacyKeyFile='+str(key)+'\nPrivacyStateDirectory='+str(state)+'\n')
    return text
   super().__init__(target,binaries,encoder,shim,True,config_transform=config)
  def ready(self):
   end=time.monotonic()+20
   while not(self.configured and self.registered):assert time.monotonic()<end;self.pump(.1)
   self.pump(.5)
  def send_network(self,slot=1,loss=False,duplicate=False,no_header=False,private=False):
   self.pump(3.5);before=len(self.board);self.stream+=1;target=91 if slot==1 else 46001
   header=self.frame('private-lc' if private else 'lc',rf.BLOCKED,target);voice=self.frame('voice',rf.BLOCKED,target);end=self.frame('private-lc' if private else 'lc',rf.BLOCKED,target,2)
   def packet(seq,flags,raw):
    data=b'DMRD'+bytes([seq])+rf.BLOCKED.to_bytes(3,'big')+target.to_bytes(3,'big')+rf.STATION.to_bytes(4,'big')+bytes([flags|(0x80 if slot==2 else 0)])+struct.pack('<I',0x43210000+self.stream)+raw+b'\0\0'
    self.sock.sendto(data,self.peer);self.pump(.065)
   if not no_header:packet(0,0x21,header)
   sequence=list(range(12))
   if loss:sequence.remove(3)
   if duplicate:sequence.insert(1,0)
   for ordinal in sequence:
    n=ordinal%6
    if loss and ordinal==4:self.pump(.45)
    packet((ordinal+1)&255,0x10 if n==0 else n,voice)
   packet(20,0x22,end);self.pump(1.2)
   return self.board[before:],voice,target
  def send_dual_network(self):
   self.pump(3.5);before=len(self.board);self.stream+=1
   targets={1:91,2:46001};voices={slot:self.frame('voice',rf.BLOCKED,target) for slot,target in targets.items()}
   def packet(slot,seq,flags,raw):
    target=targets[slot]
    data=b'DMRD'+bytes([seq])+rf.BLOCKED.to_bytes(3,'big')+target.to_bytes(3,'big')+rf.STATION.to_bytes(4,'big')+bytes([flags|(0x80 if slot==2 else 0)])+struct.pack('<I',0x53210000+self.stream*2+slot)+raw+b'\0\0'
    self.sock.sendto(data,self.peer);self.pump(.03)
   for slot,target in targets.items():packet(slot,0,0x21,self.frame('lc',rf.BLOCKED,target))
   for ordinal in range(12):
    n=ordinal%6
    for slot in targets:packet(slot,ordinal+1,0x10 if n==0 else n,voices[slot])
   for slot,target in targets.items():packet(slot,20,0x22,self.frame('lc',rf.BLOCKED,target,2))
   self.pump(1.2);return self.board[before:],voices,targets
  def send_rf(self,slot=1,private=False,source=rf.ALLOWED):
   self.pump(3.5);self.wake(rf.ALLOWED);before=len(self.board);up=len(self.uplink);target=91 if slot==1 else 46001;cmd=0x18 if slot==1 else 0x1a
   header=self.frame('private-lc' if private else 'lc',source,target);voice=self.frame('voice',source,target);end=self.frame('private-lc' if private else 'lc',source,target,2)
   self.packet(cmd,b'\x41'+header);self.pump(.07)
   for ordinal in range(12):
    n=ordinal%6;self.packet(cmd,bytes([0x20 if n==0 else n])+voice);self.pump(.065)
   self.packet(cmd,b'\x42'+end);self.pump(.1);self.packet(cmd+1);self.pump(1.1)
   return self.board[before:],voice,target,self.uplink[up:]
  def close(self):
   if hasattr(self,'processes'):
    super().close()
    for name in ('Host','Gateway'):
     text=(self.root/(name+'.log')).read_text(errors='replace');assert bytes(range(32)).hex() not in text
    shutil.copyfile(self.root/'Host.log',a.output.parent/(self.root.name+'-Host.log'))
 def check_cipher(board,voice,slot,source,target):
  frames=raw_frames(board,slot);rows=inspect(['I '+f.hex() for f in frames]);pi=None;count=0;decrypt=[];embedded=0
  for frame,row in zip(frames,rows):
   if row['kind']=='lc':
    raw=bytes.fromhex(row['lc']);assert raw[1]==0x10 and raw[2]&0x40
    assert int.from_bytes(raw[3:6],'big')==target and int.from_bytes(raw[6:9],'big')==source,(slot,row,source,target)
   elif row['kind']=='pi':
    assert pi is None and count==0 and row['algorithm']==0x25 and row['fid']==0x10 and row['key_id']==1 and row['target']==target;pi=row['mi'];assert pi
   elif row['kind']=='voice':
    assert pi is not None;index=count%6;sf=count//6;assert row['a']==(index==0)
    if index:
     assert row['cc']==1 and not row['pi_bit'] and row['lcss']==(1 if index==1 else 2 if index==4 else 0 if index==5 else 3)
     if index==5:assert row['field']==0x44428881
     if 'embedded_lc' in row:
      raw=bytes.fromhex(row['embedded_lc']);flco=raw[0]&0x3f
      if flco in (0,3):assert raw[1]==0x10 and raw[2]&0x40 and int.from_bytes(raw[3:6],'big')==target
      embedded+=1
    decrypt.append(f'D {pi} {sf} {index} '+frame.hex());count+=1
   else:assert row['type']==9,row
  assert pi is not None and count>=12 and embedded>=2
  expected_plain=inspect(['P '+voice.hex()])[0]['parameters']
  assert all(r['parameters']==expected_plain for r in inspect(decrypt))
  return dict(slot=slot,pi_mi=pi,voice_bursts_decrypted=count,embedded_lcs_checked=embedded,all_voice_lcs_private=True,pi_before_voice=True)
 def no_voice(board):
  rows=inspect(['I '+f[4:37].hex() for f in board if f[2] in (0x18,0x1a)])
  assert all(r['kind']=='data' and r['type']==9 for r in rows),rows[:3]
 broker=subprocess.Popen(['mosquitto','-p','1883'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 results={}
 try:
  time.sleep(.3);assert broker.poll() is None
  baselines=[]
  for name,binaries,mode in [('baseline',a.baseline_binaries,None),('default-off',a.binaries,None),('explicit-off',a.binaries,0)]:
   r=Radio(name,binaries,mode)
   try:
    r.ready();segments=[]
    for slot in (1,2):
     frames,_,_,up=r.send_rf(slot);assert len(up)==14;segments.extend(f.hex() for f in frames)
     frames,_,_=r.send_network(slot);segments.extend(f.hex() for f in frames)
    baselines.append(segments);print(name+' completed',flush=True)
   finally:r.close()
  assert baselines[0]==baselines[1]==baselines[2],'Disabled wire output differs from the original core'
  results['disabled_wire_comparison']=[dict(case=name,serial_frames=len(frames),sha256=hashlib.sha256('\n'.join(frames).encode()).hexdigest()) for name,frames in zip(('baseline','default-off','explicit-off'),baselines)]
  results['default_and_explicit_off_wire_identical']=True
  shared=root/'persistent-privacy';mis=[]
  r=Radio('enabled',a.binaries,1,'good',shared)
  try:
   r.ready();calls=[]
   for slot in (1,2):
    frames,voice,target=r.send_network(slot);item=check_cipher(frames,voice,slot,rf.BLOCKED,target);calls.append(item);mis.append(item['pi_mi'])
    frames,voice,target,up=r.send_rf(slot);assert len(up)==14
    # The fake master still receives plaintext LC and AMBE; local repeats are encrypted.
    headers=[f for f in up if f[15]&0x3f==0x21];assert len(headers)==1
    wire=inspect(['I '+headers[0][20:53].hex()])[0];assert bytes.fromhex(wire['lc'])[2]&0x40==0
    plain_parameters=inspect(['P '+voice.hex()])[0]['parameters']
    network_voices=[f for f in up if not(f[15]&0x20)]
    assert len(network_voices)==12
    assert all(item['parameters']==plain_parameters for item in inspect(['P '+f[20:53].hex() for f in network_voices]))
    calls.append(check_cipher(frames,voice,slot,rf.ALLOWED,target))
   frames,voice,target=r.send_network(1,loss=True,duplicate=True);calls.append(check_cipher(frames,voice,1,rf.BLOCKED,target))
   frames,voice,target=r.send_network(2,no_header=True);calls.append(check_cipher(frames,voice,2,rf.BLOCKED,target))
   frames,voices,targets=r.send_dual_network()
   dual=[check_cipher(frames,voices[slot],slot,rf.BLOCKED,targets[slot]) for slot in (1,2)]
   assert dual[0]['pi_mi']!=dual[1]['pi_mi'];results['simultaneous_dual_slot_calls']=dual
   mis=[item['pi_mi'] for item in calls+dual];assert len(mis)==len(set(mis));print('voice, late entry and simultaneous slots completed',flush=True)
   for slot in (1,2):
    frames,_,_,up=r.send_rf(slot,private=True);assert not up;no_voice(frames)
    frames,_,_,up=r.send_rf(slot,source=rf.BLOCKED);assert not up;no_voice(frames)
    frames,_,_=r.send_network(slot,private=True);no_voice(frames)
   results['encrypted_calls']=calls;results['encrypted_rf_uplink_rejected']=True;results['already_private_network_input_rejected']=True;results['plaintext_rf_uplink_parameters_preserved']=True;results['whitelist_still_rejects_unlisted']=True
   print('enabled real queues completed',flush=True)
  finally:r.close()
  # A new Host process shares the durable key sequence and gets another MI.
  r=Radio('restart',a.binaries,1,'good',shared)
  try:
   r.ready();frames,voice,target=r.send_network();item=check_cipher(frames,voice,1,rf.BLOCKED,target);assert item['pi_mi'] not in mis;results['restart_new_mi']=True;results['restart_call']=item
  finally:r.close()
  failures=[]
  for status in ('missing','permissions','format','symlink','state-permissions'):
   r=Radio('invalid-'+status,a.binaries,1,status)
   try:
    r.ready();frames,_,_=r.send_network();no_voice(frames);failures.append(status);print(status+' refused without RF voice',flush=True)
   finally:r.close()
  results['invalid_required_config_no_rf_voice']=failures
  # Strict enable parsing fails before attempting any modem or MQTT access.
  ini=root/'invalid-enable.ini';ini.write_text('[General]\nCallsign=TEST1\n[DMR]\nEnable=1\nPrivacyEnable=2\n')
  bad=subprocess.run([str(a.binaries/'MMDVM-Host'),str(ini)],capture_output=True,text=True,timeout=5)
  assert bad.returncode!=0 and 'Opening the MMDVM' not in bad.stdout+bad.stderr
  results['invalid_enable_rejected']=True
 finally:broker.terminate();broker.wait(timeout=5)
 report=dict(passed=True,checked_utc=datetime.now(timezone.utc).isoformat(),architecture=platform.machine(),build=build,test_sources_sha256={str(path.relative_to(P)):sha(path) for path in (Path(__file__),P/'scripts/test-rf-forwarding.py',P/'scripts/test-fixtures/dmr-frame-encoder.cpp',P/'scripts/test-fixtures/privacy-wire-inspector.cpp',P/'scripts/test-fixtures/pty-modem-lines.c')},checks=results,
  actual_host_queue_integration=True,radio_accessed=False,real_brandmeister_accessed=False,admin_ui_integrated=False,handheld_interoperability_verified=False,
  scope='Actual ARM64 experimental Host/Gateway, private PTY modem and authenticated fake master, inspecting and decrypting final serial bursts. No real RF, hardware or administrator UI claim.')
 a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
