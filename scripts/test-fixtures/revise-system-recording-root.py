"""Revise only an idle, stopped, failed, uniquely marked test base."""
import importlib.util,json,os,shutil,sys
from pathlib import Path
def revise(root):
    root=Path(root)
    if not (os.name=='posix' and os.geteuid()==0 and os.environ.get('DMR_SYSTEM_RECORDING_TEST')=='isolated'
            and root.resolve()!=Path('/') and not root.is_symlink() and os.path.ismount(root) and os.major(root.stat().st_dev)==7
            and all((root/'etc'/n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-system-recording-selftest-image'))
            and 'Protocol=null' in (root/'etc/mmdvm-dmr/Host.ini').read_text()):
        raise ValueError('Requires an explicitly marked disposable mounted test clone')
    assert not any(os.path.lexists(root/'var/lib/dmr-updates'/n) for n in ('job.json','pending.json','system-job.json'))
    sys.path.insert(0,'/project/dashboard')
    from dmr_dashboard.update_admin import runtime_ready
    assert runtime_ready(root)
    spec=importlib.util.spec_from_file_location('refresh_disposable_system_base',Path('/project/scripts/test-fixtures/refresh-recording-runtime.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    os.environ['DMR_RECORDING_VM_TEST']='1';module.refresh(root)
    shutil.copyfile('/project/dashboard/dmr_dashboard/update_worker.py',root/'opt/dmr-dashboard/dmr_dashboard/update_worker.py')
    assert runtime_ready(root)
    assert (root/'usr/share/dmr-system-selftest/version').read_text().strip()=='1.0'
    key=root/'usr/share/keyrings/debian-archive-keyring.pgp'
    assert key.is_file() and not key.is_symlink() and key.read_bytes()==(root/'usr/local/lib/dmr-system-recording-fixture/repo/test-archive-keyring.gpg').read_bytes()
    source=root/'etc/apt/sources.list.d/dmr-selftest.sources'
    assert source.is_file() and not source.is_symlink()
    source.write_text(source.read_text().replace('/debian-archive-keyring.gpg','/debian-archive-keyring.pgp'))
    # A test key/repository must not inherit official release identity caches.
    lists=root/'var/lib/apt/lists'
    assert lists.is_dir() and not lists.is_symlink()
    for cached in lists.iterdir():
        assert not cached.is_symlink()
        if cached.is_file() and cached.name!='lock':cached.unlink()
    for origin,destination,mode in (
        ('system-recording-guest.py','usr/local/sbin/dmr-boot-selftest',0o755),
        ('system-recording-worker.py','usr/local/lib/dmr-system-recording-fixture/worker.py',0o644)):
        path=root/destination
        assert path.is_file() and not path.is_symlink()
        shutil.copyfile(Path('/project/scripts/test-fixtures')/origin,path);path.chmod(mode)
    print(json.dumps({'revised_disposable_idle_base':True,'frozen_integrity_verified':True}))
if __name__=='__main__':revise(sys.argv[1])
