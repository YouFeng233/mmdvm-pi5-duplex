#!/usr/bin/env python3
"""Refresh frozen test runtime in a mounted marked clone; never a live upgrader."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
PROJECT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(PROJECT/'dashboard'))

def refresh(root):
    root=Path(root)
    if (sys.platform!='linux' or os.environ.get('DMR_RECORDING_VM_TEST')!='1' or root.is_symlink() or root.resolve()==Path('/')
        or not os.path.ismount(root) or os.major(root.stat().st_dev)!=7 or not all((root/'etc'/name).is_file() for name in ('dmr-ui-selftest-image','dmr-power-selftest-image'))
        or 'Protocol=null' not in (root/'etc/mmdvm-dmr/Host.ini').read_text()):
        raise ValueError('Requires a mounted, explicitly marked disposable NullController image')
    from dmr_dashboard.update_admin import runtime_ready
    from dmr_dashboard.update_bundle import _json,_read_regular,_under
    if not runtime_ready(root):raise ValueError('Existing test runtime integrity is unknown')
    if any(os.path.lexists(root/'var/lib/dmr-updates'/name) for name in ('job.json','pending.json','system-job.json')):
        raise ValueError('Test image has unfinished maintenance')
    metadata_path=_under(root,'usr/lib/dmr-updater/runtime.json');previous=_json(_read_regular(metadata_path,131072,trusted=True))
    protected={}
    for name in ('release-ed25519.der','bootstrap.json','channel.json'):
        path=_under(root,'etc/dmr-updates/'+name)
        if path.exists():protected[name]=path.read_bytes()
    spec=importlib.util.spec_from_file_location('disposable_recording_factory',PROJECT/'scripts/install-update-runtime.py')
    factory=importlib.util.module_from_spec(spec);spec.loader.exec_module(factory)
    old=os.environ.get('DMR_IMAGE_BUILD');os.environ['DMR_IMAGE_BUILD']='1'
    try:
        with tempfile.TemporaryDirectory(prefix='dmr-recording-runtime-source-') as directory:
            skeleton=Path(directory);metadata=factory.install(skeleton,PROJECT/'dashboard/dmr_dashboard',PROJECT/'deploy')
            metadata['release_trust']=previous.get('release_trust',{'configured':False})
            for name in metadata['files_sha256']:
                target=factory.safe(root,name);source=skeleton/name
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
                target.chmod(source.stat().st_mode&0o777)
            metadata_path.write_text(json.dumps(metadata,sort_keys=True)+'\n');metadata_path.chmod(0o644)
    finally:
        if old is None:os.environ.pop('DMR_IMAGE_BUILD',None)
        else:os.environ['DMR_IMAGE_BUILD']=old
    assert metadata['recording_maintenance_schema']==1 and runtime_ready(root)
    assert all((root/'etc/dmr-updates'/name).read_bytes()==data for name,data in protected.items())
    return {'test_runtime_refreshed':True,'public_trust_preserved':True,'physical_hotspot_changed':False}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('root',type=Path)
    print(json.dumps(refresh(parser.parse_args().root)))
