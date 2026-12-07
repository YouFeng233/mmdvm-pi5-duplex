"""Exercise actual Host UART packets against a legacy-firmware PTY responder."""
import json,os,pty,select,signal,struct,subprocess,tempfile,time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dashboard'))
from dmr_dashboard.settings import validate,render

def run(binary,shim=None):
 with tempfile.TemporaryDirectory() as name:
  root=Path(name);master,slave=pty.openpty();seen=[];pending=b''
  config=render(validate({'callsign':'TEST1','dmr_id':1000001,'rx_frequency':434755000,'tx_frequency':439755000,'uart_port':'/dev/ttyAMA99'}))['Host.ini'].replace('/dev/ttyAMA99',os.ttyname(slave)).replace('LocalPort=62032','LocalPort=0').replace('GatewayPort=62031','GatewayPort=52873').replace('Port=1883','Port=1884').replace('Name=dmr-host','Name=legacy-frame-test')
  (root/'Host.ini').write_text(config)
  with (root/'host.log').open('wb') as log:
   process=subprocess.Popen([binary,str(root/'Host.ini')],stdout=log,stderr=subprocess.STDOUT,env={**os.environ,**({"LD_PRELOAD":shim} if shim else {})})
   try:
    until=time.monotonic()+15
    while time.monotonic()<until and process.poll() is None:
     if not select.select([master],[],[],.1)[0]:continue
     pending+=os.read(master,4096)
     while len(pending)>=3:
      if pending[0]!=0xe0:pending=pending[1:];continue
      size=pending[1]
      if size<3:pending=pending[1:];continue
      if len(pending)<size:break
      packet=pending[:size];pending=pending[size:];command=packet[2]
      if command==0:
       body=bytes([1])+b'MMDVM_HS_Dual_Hat legacy-test'
       os.write(master,bytes([0xe0,len(body)+3,0])+body)
      elif command==4:
       unused=struct.unpack_from('<I',packet,13)[0];seen.append({'command':'SET_FREQ','unused_frequency':unused,'rx':struct.unpack_from('<I',packet,4)[0],'tx':struct.unpack_from('<I',packet,8)[0]})
       os.write(master,bytes([0xe0,4,0x70,4]) if unused==433000000 else bytes([0xe0,5,0x7f,4,4]))
      elif command==2:
       seen.append({'command':'SET_CONFIG'})
       os.write(master,bytes([0xe0,4,0x70,2]))
       return {'packets':seen,'configuration_reached':True}
    return {'packets':seen,'configuration_reached':False,'exit':process.poll(),'log':(root/'host.log').read_text()[-1800:]}
   finally:
    if process.poll() is None:process.send_signal(signal.SIGTERM)
    try:process.wait(timeout=3)
    except subprocess.TimeoutExpired:process.kill();process.wait()
    os.close(master);os.close(slave)

if __name__=='__main__':
 import argparse,hashlib
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('binary');parser.add_argument('--pty-shim',default=None)
 args=parser.parse_args();result=run(args.binary,args.pty_shim)
 result['binary_sha256']=hashlib.sha256(Path(args.binary).read_bytes()).hexdigest();result['pty_control_line_fixture']=bool(args.pty_shim)
 print(json.dumps(result));assert result['configuration_reached']
