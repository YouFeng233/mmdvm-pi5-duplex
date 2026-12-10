#!/usr/bin/python3 -B
"""Prepare only a mounted, marked, disposable NullController system-test clone."""
import hashlib,importlib.util,json,os,shutil,subprocess,sys,types
from pathlib import Path
PROJECT=Path('/project')
def command(root,args):
    return subprocess.run(['/usr/sbin/chroot',str(root),*args],check=True,capture_output=True,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LANG':'C','PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'/opt/dmr-dashboard'})
def prepare(root):
    root=Path(root)
    if not (os.name=='posix' and os.geteuid()==0 and os.environ.get('DMR_SYSTEM_RECORDING_TEST')=='isolated'
            and root.resolve()!=Path('/') and not root.is_symlink() and os.path.ismount(root) and os.major(root.stat().st_dev)==7
            and all((root/'etc'/n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image'))
            and 'Protocol=null' in (root/'etc/mmdvm-dmr/Host.ini').read_text()):
        raise ValueError('Requires a mounted explicitly marked disposable system recording clone')
    for n in ('job.json','pending.json','system-job.json'):
        if os.path.lexists(root/'var/lib/dmr-updates'/n):raise ValueError('Clone has pending maintenance')
    fixture=root/'usr/local/lib/dmr-system-recording-fixture';fixture.mkdir(exist_ok=False)
    app=root/'opt/dmr-dashboard/dmr_dashboard';old=fixture/'original-app'
    app.rename(old);shutil.copytree('/results/application-final',app)
    if (old/'native').exists():
        if any(p.is_symlink() for p in (old/'native').rglob('*')):raise ValueError('Unexpected native symlink')
        shutil.copytree(old/'native',app/'native')
    for p in app.rglob('*'):
        if p.is_symlink():raise ValueError('Unexpected prepared application symlink')
        p.chmod(0o755 if p.is_dir() or 'native' in p.relative_to(app).parts and p.name in ('MMDVM-Host','DMRGateway') else 0o644)
    spec=importlib.util.spec_from_file_location('refresh',PROJECT/'scripts/test-fixtures/refresh-recording-runtime.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    os.environ['DMR_RECORDING_VM_TEST']='1';module.refresh(root)
    (root/'etc/dmr-system-recording-selftest-image').touch()
    shutil.copytree('/results/repo',fixture/'repo')
    sources=fixture/'original-apt';sources.mkdir()
    paths=[root/'etc/apt/sources.list',*(root/'etc/apt/sources.list.d').glob('*.sources'),*(root/'etc/apt/sources.list.d').glob('*.list')]
    for p in paths:
        if p.exists():p.rename(sources/p.name)
    key=root/'usr/share/keyrings/debian-archive-keyring.pgp'
    if key.exists():shutil.copyfile(key,sources/'debian-archive-keyring.pgp')
    shutil.copyfile(fixture/'repo/test-archive-keyring.gpg',key);key.chmod(0o644)
    (root/'etc/apt/sources.list.d/dmr-selftest.sources').write_text('Types: deb\nURIs: http://deb.debian.org/debian\nSuites: trixie\nComponents: main\nArchitectures: arm64\nSigned-By: /usr/share/keyrings/debian-archive-keyring.pgp\n')
    # A test key/repository must not inherit official release identity caches.
    lists=root/'var/lib/apt/lists'
    assert lists.is_dir() and not lists.is_symlink()
    for cached in lists.iterdir():
        assert not cached.is_symlink()
        if cached.is_file() and cached.name!='lock':cached.unlink()
    hosts=root/'etc/hosts';shutil.copyfile(hosts,sources/'hosts')
    hosts.write_text('127.0.0.1 deb.debian.org\n'+hosts.read_text())
    (root/'etc/apt/apt.conf.d/99-dmr-selftest').write_text('Acquire::http::Proxy "DIRECT";\nAcquire::Languages "none";\n')
    if not any(line.startswith('dmr-recorder:') for line in (root/'etc/passwd').read_text().splitlines()):
        command(root,['/usr/sbin/useradd','--system','--no-create-home','--user-group','--shell','/usr/sbin/nologin','dmr-recorder'])
    row=next(x.split(':') for x in (root/'etc/passwd').read_text().splitlines() if x.startswith('dmr-recorder:'))
    uid,gid=int(row[2]),int(row[3]);assert uid!=0
    dashboard_gid=int(next(x.split(':')[2] for x in (root/'etc/group').read_text().splitlines() if x.startswith('dmr-dashboard:')))
    sys.path.insert(0,str(PROJECT/'dashboard'))
    from dmr_dashboard.recording_config import DEFAULTS,prepare as storage_prepare
    from dmr_dashboard.recording_component import EXPECTED
    config={**DEFAULTS,'enabled':False,'retention_days':0,'nfs_enabled':True,'nfs_source':'synthetic:/dmr'}
    config_path=root/'etc/mmdvm-dmr/recording.json';config_path.write_text(json.dumps(config)+'\n');os.chown(config_path,0,gid);config_path.chmod(0o640)
    storage_prepare(root,account=types.SimpleNamespace(pw_uid=uid,pw_gid=gid),dashboard_gid=dashboard_gid)
    lock=root/'run/lock/dmr-recording-writes.lock';lock.touch(exist_ok=True);os.chown(lock,0,gid);lock.chmod(0o640)
    for name,data in EXPECTED.items():
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);p.chmod(0o644)
    wants=root/'etc/systemd/system/multi-user.target.wants';wants.mkdir(parents=True,exist_ok=True)
    (wants/'dmr-recording.service').symlink_to('../dmr-recording.service')
    seed=r"""import sys
sys.path.insert(0,'/opt/dmr-dashboard')
from dmr_dashboard.recording_store import RecordingStore
from dmr_dashboard.recording_archive import ArchiveQueue
from dmr_dashboard.recording_dmr import parse
store=RecordingStore('/var/lib/dmr-recordings',archive_required=True,archive_target={'directory':'/mnt/nas/dmr-recordings','source':'synthetic:/dmr'})
for slot,direction in ((1,'RF'),(2,'NET')):
 raw=b'DMRD'+bytes([1])+int(1000001).to_bytes(3,'big')+int(9).to_bytes(3,'big')+bytes(4)+bytes([16|(128 if slot==2 else 0)])+slot.to_bytes(4,'big')+bytes(35)
 handle=store.start(parse(raw),direction,0);store.write(handle,bytes([1,0])*480);store.finish(handle,{'ended_reason':'ptt_release'})
ArchiveQueue(store).discover();store.close()
"""
    (fixture/'seed.py').write_text(seed);(fixture/'seed.py').chmod(0o644)
    subprocess.run(['/usr/sbin/chroot','--userspec='+str(uid)+':'+str(gid),'--groups='+str(gid),str(root),'/usr/bin/python3','-B','/usr/local/lib/dmr-system-recording-fixture/seed.py'],check=True,capture_output=True,env={'PATH':'/usr/bin:/bin','LANG':'C','PYTHONPATH':'/opt/dmr-dashboard'})
    command(root,['/usr/bin/dpkg','-i','/usr/local/lib/dmr-system-recording-fixture/repo/debian/pool/main/d/linux-dmr-system-selftest/linux-dmr-system-selftest_1.0_all.deb'])
    shutil.copyfile(PROJECT/'scripts/test-fixtures/system-recording-guest.py',root/'usr/local/sbin/dmr-boot-selftest')
    (root/'usr/local/sbin/dmr-boot-selftest').chmod(0o755)
    shutil.copyfile(PROJECT/'scripts/test-fixtures/system-recording-worker.py',fixture/'worker.py')
    (fixture/'worker.py').chmod(0o644)
    files={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'usr/lib/dmr-updater').rglob('*') if p.is_file() and p.suffix=='.py'}
    Path('/results/prepared.json').write_text(json.dumps({'prepared':True,'frozen_source_sha256':files,'recorder_uid':uid,'recorder_gid':gid},indent=2))
    print(json.dumps({'prepared':True,'recorder_nonroot':uid!=0,'physical_pi_changed':False}))
if __name__=='__main__':prepare(sys.argv[1])
