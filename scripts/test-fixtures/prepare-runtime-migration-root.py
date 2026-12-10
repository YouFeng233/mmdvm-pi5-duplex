"""Offline, mounted disposable NullController clone only; never a live root."""
import hashlib,importlib.util,json,os,shutil,subprocess,sys,tempfile
from pathlib import Path

def prepare(root):
    root=Path(root)
    if not (os.environ.get('DMR_RUNTIME_VM_TEST')=='isolated' and os.geteuid()==0
            and root.resolve()!=Path('/') and not root.is_symlink() and os.path.ismount(root)
            and all((root/'etc'/n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image'))
            and 'Protocol=null' in (root/'etc/mmdvm-dmr/Host.ini').read_text()):raise ValueError('Explicitly mounted disposable runtime clone required')
    for name in ('etc/systemd/system/dmr-recording.service','usr/lib/tmpfiles.d/dmr-recording.conf','var/lib/dmr-updates/job.json','var/lib/dmr-updates/pending.json','var/lib/dmr-updates/system-job.json'):
        if os.path.lexists(root/name):raise ValueError('Clone has recording or pending maintenance')
    manifest=json.loads(Path('/legacy/legacy-code.json').read_text())
    sys.path.insert(0,'/project/scripts')
    from runtime_bundle import PATHS
    assert set(manifest['files_sha256'])==PATHS
    for name,expected in manifest['files_sha256'].items():
        source=Path('/legacy')/name;assert hashlib.sha256(source.read_bytes()).hexdigest()==expected
        target=root/name;assert target.is_file() and not target.is_symlink()
        target.write_bytes(source.read_bytes());target.chmod(0o755 if name.startswith('usr/local/sbin/') else 0o644)
    fixture=root/'usr/local/lib/dmr-runtime-fixture'
    key=fixture/'key.pem';public=fixture/'public.der'
    subprocess.run(['/usr/bin/openssl','genpkey','-algorithm','ED25519','-out',str(key)],check=True,capture_output=True);key.chmod(0o600)
    subprocess.run(['/usr/bin/openssl','pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public)],check=True,capture_output=True)
    trust=root/'etc/dmr-updates';key_id=hashlib.sha256(public.read_bytes()).hexdigest()
    entries={'release-ed25519.der':public.read_bytes(),'bootstrap.json':(json.dumps({'schema':1,'product':'mmdvm-pi5-duplex','key_id':key_id,'minimum_sequence':0})+'\n').encode(),
             'channel.json':(json.dumps({'schema':1,'product':'mmdvm-pi5-duplex','name':'preview','key_id':key_id,'index_url':'https://runtime-test.invalid/index.json'})+'\n').encode()}
    for name,data in entries.items():(trust/name).write_bytes(data);(trust/name).chmod(0o644)
    meta={'schema':1,'application_self_update':False,'recording_maintenance_schema':0,'files_sha256':manifest['files_sha256'],
          'release_trust':{'configured':True,'key_id':key_id,'minimum_sequence':0,'channel':'preview','files_sha256':{n:hashlib.sha256(v).hexdigest() for n,v in entries.items()}}}
    (root/'usr/lib/dmr-updater/runtime.json').write_text(json.dumps(meta,sort_keys=True)+'\n')
    (fixture/'legacy-code.json').write_text(json.dumps(manifest,sort_keys=True)+'\n')
    spec=importlib.util.spec_from_file_location('runtime_factory','/project/scripts/install-update-runtime.py')
    factory=importlib.util.module_from_spec(spec);spec.loader.exec_module(factory)
    with tempfile.TemporaryDirectory() as directory:
        previous=os.environ.get('DMR_IMAGE_BUILD');os.environ['DMR_IMAGE_BUILD']='1'
        try:factory.install(Path(directory),Path('/project/dashboard/dmr_dashboard'),Path('/project/deploy'))
        finally:
            if previous is None:os.environ.pop('DMR_IMAGE_BUILD',None)
            else:os.environ['DMR_IMAGE_BUILD']=previous
        shutil.copytree(directory,fixture/'new-factory')
    (root/'etc/dmr-runtime-migration-selftest-image').write_text('Disposable synthetic runtime migration clone; never flash\n')
    print(json.dumps({'prepared':True,'legacy_code_files':13,'recording_installed':False,'physical_device_touched':False}))

if __name__=='__main__':prepare(Path(sys.argv[1]))