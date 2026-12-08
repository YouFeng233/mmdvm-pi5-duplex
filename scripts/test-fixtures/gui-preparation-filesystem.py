#!/usr/bin/python3
"""Exercise actual image preparation on a tiny disposable ext4 loop image."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile

assert os.geteuid()==0 and os.environ.get('DMR_TEST_GUI_PRESERVATION')=='1' and Path('/.dockerenv').is_file()
IMAGE=Path('/image/dmr-pi5-dev.img');OUTPUT=Path('/output/dmr-pi5-dev.img');PROJECT=Path('/project')
assert not IMAGE.exists() and not OUTPUT.exists()
checks={}
def run(args,**kwargs):return subprocess.run(args,check=True,capture_output=True,text=True,timeout=60,**kwargs)
@contextmanager
def mounted(image,format_new=False):
    assert image.parent in (Path('/image'),Path('/output')) and image.is_file() and not image.is_symlink()
    loop=run(['losetup','--find','--show','--offset',str(1024*1024),'--sizelimit',str(32*1024*1024),str(image)]).stdout.strip()
    assert re.fullmatch('/dev/loop[0-9]+',loop)
    active=False
    with tempfile.TemporaryDirectory(prefix='gui-prep-mount-',dir='/work') as directory:
        root=Path(directory)
        try:
            backing=run(['losetup','--noheadings','--output','BACK-FILE',loop]).stdout.strip()
            assert Path(backing).resolve()==image.resolve(),backing
            if format_new:run(['mkfs.ext4','-F','-q',loop])
            run(['mount',loop,str(root)]);active=True
            yield root
        finally:
            if active:run(['umount',str(root)])
            run(['losetup','-d',loop])
TRACKED=('opt/dmr-dashboard/dmr_dashboard/__init__.py','opt/dmr-dashboard/dmr_dashboard/keep.bin','usr/lib/dmr-updater/runtime.json','usr/local/sbin/dmr-app-update','etc/systemd/system/dmr-dashboard.service','usr/local/bin/dmr-kiosk')
def identities(root):
    result={}
    for name in TRACKED:
        p=root/name;info=p.stat();result[name]={'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'mode':stat.S_IMODE(info.st_mode),'uid':info.st_uid,'gid':info.st_gid}
    return result
with IMAGE.open('xb') as image:
    image.truncate(64*1024*1024);mbr=bytearray(512);mbr[510:]=b'\x55\xaa';struct.pack_into('<II',mbr,470,2048,65536);image.seek(0);image.write(mbr)
with mounted(IMAGE,True) as root:
    for name in TRACKED:
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(('BASELINE '+name+'\n').encode());path.chmod(0o400)
    (root/'opt/dmr-dashboard/dmr_dashboard/__init__.py').write_text('__version__ = "0.0.1-test"\n')
    os.chown(root/'opt/dmr-dashboard/dmr_dashboard/keep.bin',12345,12345)
    for name in ('var/lib/systemd/timesync','usr/local/sbin','usr/local/bin'): (root/name).mkdir(parents=True,exist_ok=True)
    (root/'etc/dmr-image.json').write_text(json.dumps({'revision':'v0.0.1-test'}));(root/'etc/dmr-headless-image').touch()
    before=identities(root)
run(['/bin/sh',str(PROJECT/'scripts/prepare-gui-test-image.sh')],env={**os.environ,'DMR_TEST_APP_OVERLAY':'0'})
with mounted(OUTPUT) as root:
    after=identities(root);checks['default_preserves_program_bytes_owners_and_modes']=before==after
    checks['default_does_not_declare_source_overlay']=not (root/'etc/dmr-ui-overlay.json').exists()
    checks['default_still_installs_test_driver']=(root/'usr/local/sbin/dmr-boot-selftest').is_file()
OUTPUT.rename('/output/default-preserved.img')
run(['/bin/sh',str(PROJECT/'scripts/prepare-gui-test-image.sh')],env={**os.environ,'DMR_TEST_APP_OVERLAY':'1'})
with mounted(OUTPUT) as root:
    metadata=json.loads((root/'etc/dmr-ui-overlay.json').read_text())
    source=(PROJECT/'dashboard/dmr_dashboard/__init__.py').read_bytes()
    checks['explicit_overlay_installs_selected_source']=(root/'opt/dmr-dashboard/dmr_dashboard/__init__.py').read_bytes()==source
    checks['overlay_records_source_hash_and_unchanged_base_revision']=metadata['source_sha256']==hashlib.sha256(source).hexdigest() and metadata['base_revision']=='v0.0.1-test' and json.loads((root/'etc/dmr-image.json').read_text())['revision']=='v0.0.1-test'
    checks['overlay_freezes_updater_and_installs_public_profile']=json.loads((root/'usr/lib/dmr-updater/runtime.json').read_text())['release_trust']['configured'] is True
result={'schema':1,'environment':'Tiny synthetic ext4 filesystem; actual preparation shell script and loop mounts, not a boot test','checks':checks,'passed':all(checks.values()),'driver_sha256':hashlib.sha256((PROJECT/'scripts/prepare-gui-test-image.sh').read_bytes()).hexdigest()}
Path('/results/preservation.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
assert result['passed']
