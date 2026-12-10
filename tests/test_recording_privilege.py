"""Real non-root process/FD/raw capability test in an explicitly isolated container."""
import copy
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import types
import unittest
from dmr_dashboard.recording_config import DEFAULTS,prepare
from dmr_dashboard.recording_rpc import request
from test_recording_dmr import packet,FIXTURES

@unittest.skipUnless(os.environ.get('DMR_RECORDING_PRIVILEGE_TEST')=='isolated' and
                     os.environ.get('DMR_AUDIO_LIBRARY') and os.geteuid()==0 and shutil.which('setpriv'),
                     'requires root isolated namespace and explicit privilege-test opt-in')
class PrivilegeTest(unittest.TestCase):
    def test_real_unprivileged_daemon_cannot_access_admin_control_and_records_two_slots(self):
        recorder=60001;web=60002
        with tempfile.TemporaryDirectory(prefix='dmr-recorder-privilege-') as directory:
            root=Path(directory);root.chmod(0o755)
            config=copy.deepcopy(DEFAULTS);config.update(enabled=True,retention_days=0,channels=[
                {'slot':1,'target':9,'private':False,'direction':'RF'},
                {'slot':2,'target':9,'private':False,'direction':'NET'}])
            folder=root/'etc/mmdvm-dmr';folder.mkdir(parents=True)
            path=folder/'recording.json';path.write_text(json.dumps(config));os.chown(path,0,recorder);path.chmod(0o640)
            prepare(root,account=types.SimpleNamespace(pw_uid=recorder,pw_gid=recorder),dashboard_gid=web)
            lock=root/'run/lock/dmr-recording-writes.lock';lock.parent.mkdir(mode=0o755)
            lock.write_bytes(b'');os.chown(lock,0,recorder);lock.chmod(0o640)
            control_dir=root/'run/dmr-control';control_dir.mkdir(mode=0o750)
            os.chown(control_dir,0,web)
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as admin,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as host,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as gateway:
                admin.bind(str(control_dir/'control.sock'));admin.listen()
                os.chown(control_dir/'control.sock',0,web);os.chmod(control_dir/'control.sock',0o660)
                checks=root/'role-check.py'
                checks.write_text("""import os,socket,sys
from pathlib import Path
root=Path(sys.argv[1])
assert os.geteuid()==60001 and os.getegid()==60001 and 60002 not in os.getgroups()
try:os.open(root/'etc/mmdvm-dmr/recording.json',os.O_WRONLY)
except PermissionError:pass
else:raise AssertionError('recorder could modify root configuration')
with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
 try:s.connect(str(root/'run/dmr-control/control.sock'))
 except PermissionError:pass
 else:raise AssertionError('recorder could access privileged admin control')
print('Dedicated recorder cannot write configuration or access admin control')
""")
                checks.chmod(0o644)
                role=['setpriv','--reuid='+str(recorder),'--regid='+str(recorder),'--clear-groups',
                      '--inh-caps=+net_raw','--ambient-caps=+net_raw']
                result=subprocess.run(role+[sys.executable,'-B',str(checks),str(root)],capture_output=True,text=True,check=True)
                host.bind(('127.0.0.1',0));gateway.bind(('127.0.0.1',0))
                host.settimeout(1);gateway.settimeout(1)
                hp=host.getsockname()[1];gp=gateway.getsockname()[1]
                env={**os.environ,'DMR_RECORDING_TEST_ROOT':'1','DMR_RECORDING_TEST_WEB_UID':str(web)}
                process=subprocess.Popen(role+[sys.executable,'-B','-m','dmr_dashboard.recording_service',
                    '--root',str(root),'--host-port',str(hp),'--gateway-port',str(gp)],
                    env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                endpoint=root/'run/dmr-recording/service.sock'
                def status():return request('status',socket_path=endpoint,expected_uid=recorder)
                def wait(predicate):
                    deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        if process.poll() is not None:raise AssertionError(process.communicate()[1])
                        try:
                            value=status()
                            if predicate(value):return value
                        except OSError:pass
                        time.sleep(.01)
                    raise AssertionError('Same live recorder process did not become ready')
                try:
                    wait(lambda value:value['ready'])
                    runtime_group=endpoint.stat().st_gid
                    self.assertEqual(runtime_group,web)
                    proc=Path('/proc')/str(process.pid)/'status'
                    fields=dict(line.split(':',1) for line in proc.read_text().splitlines() if ':' in line)
                    self.assertEqual(int(fields['Uid'].split()[1]),recorder)
                    self.assertEqual(int(fields['CapEff'].strip(),16),1<<13)
                    # The actual web UID can read through the authorized RPC;
                    # it cannot traverse the 0700 recording directory directly.
                    command="""from dmr_dashboard.recording_rpc import request
import sys
value=request('status',socket_path=sys.argv[1],expected_uid=60001)
assert value['ready'] is True
print('Web UID read-only RPC succeeded')
"""
                    subprocess.run(['setpriv','--reuid='+str(web),'--regid='+str(web),'--clear-groups',
                                    sys.executable,'-B','-c',command,str(endpoint)],check=True,capture_output=True,text=True,env=env)
                    def send(data,direction):
                        source,target,port=(host,gateway,gp) if direction=='RF' else (gateway,host,hp)
                        source.sendto(data,('127.0.0.1',port));self.assertEqual(target.recv(128),data)
                    for slot,direction in ((1,'RF'),(2,'NET')):send(packet('header',slot=slot,seq=0),direction)
                    frames=Path(os.environ['DMR_AUDIO_VECTORS']).read_bytes()
                    for n in range(40):
                        bits=''.join(format(x,'08b') for x in frames[n*27:n*27+27])
                        burst=bytearray(int(bits[:108]+'0'*48+bits[108:],2).to_bytes(33,'big'))
                        emb=bytes.fromhex(FIXTURES['emb']['16'])
                        for index,mask in ((13,15),(14,240),(18,15),(19,240)):
                            burst[index]=(burst[index]&~mask)|(emb[index]&mask)
                        for slot,direction in ((1,'RF'),(2,'NET')):
                            data=bytearray(packet(slot=slot,seq=n+1));data[20:53]=burst;send(bytes(data),direction)
                    for slot,direction in ((1,'RF'),(2,'NET')):send(packet('end',slot=slot,seq=41),direction)
                    value=wait(lambda value:value['recordings']==2)
                    items=request('list',socket_path=endpoint,expected_uid=recorder)['items']
                    self.assertEqual({(x['slot'],x['direction'],x['audio_seconds']) for x in items},{(1,'RF',2.4),(2,'NET',2.4)})
                    for item in items:
                        fd,size=request('audio',{'id':item['id']},socket_path=endpoint,expected_uid=recorder)
                        self.assertEqual(os.fstat(fd).st_uid,recorder);os.close(fd);self.assertEqual(size,38444)
                    print('PASS real non-root CLI: only CAP_NET_RAW, admin-control denied, web-RPC allowed, two WAVs persisted')
                finally:
                    if process.poll() is None:process.terminate()
                    try:process.wait(timeout=8)
                    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
                    if process.stdout:process.stdout.close()
                    if process.stderr:process.stderr.close()
