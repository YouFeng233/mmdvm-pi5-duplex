"""Prepare only a mounted marked NullController launcher-test overlay."""
import hashlib,importlib.util,json,os,shutil,subprocess,sys,tempfile
from pathlib import Path

def prepare(root):
    root=Path(root)
    if not (os.name=='posix' and os.geteuid()==0 and os.environ.get('DMR_LAUNCHER_TEST')=='isolated'
            and root.resolve()!=Path('/') and not root.is_symlink() and os.path.ismount(root) and os.major(root.stat().st_dev)==7
            and all((root/'etc'/n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image'))
            and 'Protocol=null' in (root/'etc/mmdvm-dmr/Host.ini').read_text()):
        raise ValueError('Requires an explicitly marked disposable mounted launcher clone')
    for name in ('etc/systemd/system/dmr-recording.service','var/lib/dmr-updates/job.json','var/lib/dmr-updates/pending.json','var/lib/dmr-updates/system-job.json','var/lib/dmr-runtime-updates/management.json'):
        if os.path.lexists(root/name):raise ValueError('Clone has recorder or unfinished maintenance')
    fixture=root/'usr/local/lib/dmr-launcher-fixture'
    if fixture.exists():
        assert not fixture.is_symlink() and not any(fixture.iterdir()) and not (root/'etc/dmr-launcher-selftest-image').exists()
        fixture.rmdir()
    fixture.mkdir(exist_ok=False)
    sys.path.insert(0,'/project/scripts')
    from runtime_bundle import verify,build,PATHS,LAUNCHERS,digest,openssl
    from runtime_store import RuntimeStore,SYSTEM_LAUNCHER,SYSTEM_CRLF
    runtime=RuntimeStore(root);state=runtime.state();assert state['job'] is None
    original_floor=state['floor']
    public_source=Path('/tmp/launcher-existing-public.der');public_source.write_bytes(Path('/project/deploy/update-trust/release-ed25519.der').read_bytes());public_source.chmod(0o600)
    old=verify(Path('/previous-runtime/runtime.zip'),public_source,0)
    assert old.manifest['sequence']==1 and len(old.payload)==13 and old.payload[SYSTEM_LAUNCHER]==SYSTEM_CRLF
    candidate=verify(Path('/candidate-runtime/runtime.zip'),public_source,1)
    assert candidate.manifest['sequence']==2
    tools=root/'usr/local/lib/dmr-runtime-migration';tools.mkdir(exist_ok=True)
    assert not tools.is_symlink()
    print(json.dumps({'preserved_original_lab_tool_entries':sorted(p.name for p in tools.iterdir())}),flush=True)
    tools.rename(fixture/'original-lab-tools');tools.mkdir(mode=0o755)
    # Exact signed source from the earlier live migration, in a synthetic clone.
    for name,data in old.payload.items():
        p=root/name;assert p.is_file() and not p.is_symlink();p.write_bytes(data);p.chmod(0o755 if name in LAUNCHERS else 0o644)
    with tempfile.TemporaryDirectory(dir='/run/signing') as directory,tempfile.TemporaryDirectory() as staging:
        key=Path(directory)/'test.pem';public=Path(directory)/'test.der'
        openssl(['genpkey','-algorithm','ED25519','-out',str(key)]);key.chmod(0o600)
        openssl(['pkey','-in',str(key),'-pubout','-outform','DER','-out',str(public)])
        kid=digest(public.read_bytes());trust=root/'etc/dmr-updates'
        entries={'release-ed25519.der':public.read_bytes(),
                 'bootstrap.json':(json.dumps({'schema':1,'product':'mmdvm-pi5-duplex','key_id':kid,'minimum_sequence':0})+'\n').encode(),
                 'channel.json':(json.dumps({'schema':1,'product':'mmdvm-pi5-duplex','name':'preview','key_id':kid,'index_url':'https://launcher-test.invalid/index.json'})+'\n').encode()}
        for name,data in entries.items():
            p=trust/name;assert not p.is_symlink();p.write_bytes(data);p.chmod(0o644)
        metadata={'schema':1,'application_self_update':False,'recording_maintenance_schema':1,'files_sha256':{n:digest(v) for n,v in old.payload.items()},
                  'release_trust':{'configured':True,'key_id':kid,'minimum_sequence':0,'channel':'preview','files_sha256':{n:digest(v) for n,v in entries.items()}},
                  'runtime_release':{k:old.manifest[k] for k in ('sequence','version')}}
        metadata['runtime_release']['archive_sha256']=old.archive_sha256
        p=root/'usr/lib/dmr-updater/runtime.json';p.write_text(json.dumps(metadata,sort_keys=True)+'\n');p.chmod(0o644)
        assert runtime.inspect()['metadata']['recording_maintenance_schema']==1
        # Rekeying is test setup only; keep source floor/snapshots, retire old-key rollback.
        for item in state['snapshots']:item['status']='retired'
        state['rollback']=None;runtime.save(state);assert runtime.state()['floor']==original_floor
        binding=runtime.state_dir/'device.json'
        if binding.exists():binding.rename(fixture/'original-binding.json')
        for name in ('runtime_bundle','runtime_store','runtime_device','runtime_lifecycle','runtime_migrate'):
            p=root/'usr/local/lib/dmr-runtime-migration'/(name+'.py')
            assert not p.is_symlink();shutil.copyfile(Path('/legacy-tools')/(name+'.py'),p);p.chmod(0o644)
        assert {p.name for p in (root/'usr/local/lib/dmr-runtime-migration').iterdir()}=={n+'.py' for n in ('runtime_bundle','runtime_store','runtime_device','runtime_lifecycle','runtime_migrate')}
        newtools=fixture/'new-tools';newtools.mkdir()
        for name in ('runtime_bundle','runtime_store','runtime_device','runtime_lifecycle','runtime_migrate'):
            shutil.copyfile(Path('/project/scripts')/(name+'.py'),newtools/(name+'.py'));(newtools/(name+'.py')).chmod(0o644)
        tool_hashes={'before':{p.name:digest(p.read_bytes()) for p in tools.iterdir()},'after':{p.name:digest(p.read_bytes()) for p in newtools.iterdir()}}
        (fixture/'tools.json').write_text(json.dumps(tool_hashes)+chr(10))
        launcher=root/'usr/local/sbin/dmr-runtime-migrate';assert not launcher.is_symlink()
        shutil.copyfile('/project/deploy/bin/dmr-runtime-migrate',launcher);launcher.chmod(0o755)
        spec=importlib.util.spec_from_file_location('factory','/project/scripts/install-update-runtime.py')
        factory=importlib.util.module_from_spec(spec);spec.loader.exec_module(factory)
        fresh=Path(staging)/'factory';fresh.mkdir();os.environ['DMR_IMAGE_BUILD']='1'
        factory.install(fresh,Path('/project/dashboard/dmr_dashboard'),Path('/project/deploy'))
        assert all((fresh/n).read_bytes()==data for n,data in candidate.payload.items())
        targets=[{'compatible':'raspberrypi,4-model-b','architecture':'arm64','os_id':'debian','os_major':'13'}]
        packages={}
        for offset,label in ((2,'kill'),(3,'good'),(4,'final')):
            path=fixture/(label+'.zip');packages[label]=build(fresh,key,path,'0.1.2-test.'+str(offset),original_floor+offset,targets)
        bad=fresh/'usr/lib/dmr-updater/dmr_dashboard/update_worker.py';bad.write_text("raise RuntimeError('Synthetic candidate health failure')\n")
        p=fresh/'usr/lib/dmr-updater/runtime.json';meta=json.loads(p.read_text());meta['files_sha256']['usr/lib/dmr-updater/dmr_dashboard/update_worker.py']=digest(bad.read_bytes());p.write_text(json.dumps(meta)+'\n')
        packages['bad']=build(fresh,key,fixture/'bad.zip','0.1.2-test.1',original_floor+1,targets)
    (fixture/'fixture.json').write_text(json.dumps({'original_floor':original_floor,'old_signed_archive_sha256':old.archive_sha256,'candidate_signed_archive_sha256':candidate.archive_sha256,'packages':packages,'synthetic_key':True,'production_identity_used_for_signing':False})+'\n')
    for name,destination in (('launcher-migration-guest.py',root/'usr/local/sbin/dmr-boot-selftest'),('launcher-migration-worker.py',fixture/'worker.py'),('launcher-tools-upgrade.py',fixture/'tools-upgrade.py')):
        shutil.copyfile(Path('/project/scripts/test-fixtures')/name,destination);destination.chmod(0o755 if name.endswith('guest.py') else 0o644)
    power=root/'var/lib/dmr-updates/power-request.json'
    if power.exists():power.rename(fixture/'original-lab-power-request.json')
    (root/'etc/dmr-launcher-selftest-image').write_text('Disposable no-network overlay; never flash\n')
    print(json.dumps({'prepared':True,'old_signed_files':13,'original_floor_preserved':original_floor,'test_packages':4,'physical_pi_changed':False}),flush=True)

def revise(root):
    root=Path(root)
    if not (os.name=='posix' and os.geteuid()==0 and os.environ.get('DMR_LAUNCHER_TEST')=='isolated'
            and root.resolve()!=Path('/') and not root.is_symlink() and os.path.ismount(root) and os.major(root.stat().st_dev)==7
            and all((root/'etc'/n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-launcher-selftest-image'))
            and 'Protocol=null' in (root/'etc/mmdvm-dmr/Host.ini').read_text()):
        raise ValueError('Requires an explicitly marked disposable mounted launcher revision')
    fixture=root/'usr/local/lib/dmr-launcher-fixture'
    config=json.loads((fixture/'fixture.json').read_text())
    sys.path.insert(0,'/project/scripts')
    from runtime_store import RuntimeStore
    runtime=RuntimeStore(root);state=runtime.state()
    assert state['floor']==config['original_floor'] and state['job'] is None and state['schema']==1
    assert not (runtime.state_dir/'management.json').exists()
    old=json.loads((fixture/'tools.json').read_text())['before']
    tools=root/'usr/local/lib/dmr-runtime-migration'
    assert {p.name for p in tools.iterdir()}==set(old)
    assert all(hashlib.sha256((tools/n).read_bytes()).hexdigest()==v for n,v in old.items())
    meta=runtime.inspect()['metadata']
    assert meta['runtime_release']['archive_sha256']==config['old_signed_archive_sha256']
    for name,label in config['packages'].items():
        assert hashlib.sha256((fixture/(name+'.zip')).read_bytes()).hexdigest()==label['archive_sha256']
    for name,destination in (('launcher-migration-guest.py',root/'usr/local/sbin/dmr-boot-selftest'),('launcher-migration-worker.py',fixture/'worker.py'),('launcher-tools-upgrade.py',fixture/'tools-upgrade.py')):
        assert destination.is_file() and not destination.is_symlink()
        shutil.copyfile(Path('/project/scripts/test-fixtures')/name,destination)
        destination.chmod(0o755 if name.endswith('guest.py') else 0o644)
    print(json.dumps({'only_failed_lab_scripts_revised':True,'legacy_integrity_and_floor_preserved':True}),flush=True)

if __name__=='__main__':
    (revise if len(sys.argv)==3 and sys.argv[2]=='--revise' else prepare)(sys.argv[1])

