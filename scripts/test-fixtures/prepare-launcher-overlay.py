"""Edit only an existing new marked-lab qcow2 overlay, never its backing seed."""
import json,os,re,struct,subprocess,sys,time
from pathlib import Path
if not (os.name=='posix' and os.geteuid()==0 and os.environ.get('DMR_LAUNCHER_TEST')=='isolated'
        and set(os.listdir('/sys/class/net'))=={'lo'} and all(os.path.ismount(p) for p in ('/image','/source'))):
    raise SystemExit('Requires an explicitly marked disposable launcher overlay container')
def run(args):return subprocess.run(args,check=True,capture_output=True,text=True,timeout=240).stdout.strip()
image=Path('/image/launcher.qcow2')
if not image.exists():
    assert not sys.argv[1:] and not any(image.parent.iterdir())
    run(['qemu-img','create','-f','qcow2','-F','raw','-b','/source/continuation.img',str(image)])
info=json.loads(run(['qemu-img','info','--output=json',str(image)]))
assert info['format']=='qcow2' and info['backing-filename']=='/source/continuation.img'
export=Path('/tmp/dmr-launcher-export');export.touch(exist_ok=False)
node={'driver':'qcow2','node-name':'lab','file':{'driver':'file','filename':str(image)},'backing':{'driver':'raw','file':{'driver':'file','filename':'/source/continuation.img'},'read-only':True}}
daemon=subprocess.Popen(['qemu-storage-daemon','--blockdev',json.dumps(node),'--export','type=fuse,id=lab,node-name=lab,mountpoint='+str(export)+',writable=on'])
root=Path('/tmp/dmr-launcher-root');root.mkdir();loop=None
try:
    for _ in range(100):
        if os.path.ismount(export):break
        if daemon.poll() is not None:raise RuntimeError('Storage daemon exited')
        time.sleep(.1)
    assert os.path.ismount(export)
    with export.open('rb') as f:header=f.read(512)
    start,size=struct.unpack_from('<II',header,470)
    loop=run(['losetup','--find','--show','--offset',str(start*512),'--sizelimit',str(size*512),str(export)])
    assert re.fullmatch('/dev/loop[0-9]+',loop)
    run(['mount',loop,str(root)])
    revise=sys.argv[1:]==['--revise']
    assert (root/'etc/dmr-launcher-selftest-image').exists()==revise
    subprocess.run(['/usr/bin/python3','-B','/project/scripts/test-fixtures/prepare-launcher-root.py',str(root),*(['--revise'] if revise else [])],check=True,timeout=240)
    run(['sync'])
finally:
    if os.path.ismount(root):run(['umount',str(root)])
    if loop is not None:run(['losetup','--detach',loop])
    if os.path.ismount(export):run(['umount',str(export)])
    daemon.terminate()
    try:daemon.wait(timeout=5)
    except subprocess.TimeoutExpired:daemon.kill();daemon.wait()
