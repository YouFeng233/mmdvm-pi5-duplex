#!/usr/bin/env python3
"""Validate the corresponding upstream source bundle before placing it in an image."""
import argparse
import hashlib
import json
from pathlib import Path


def verify(bundle,project):
    bundle=Path(bundle);project=Path(project)
    lock=json.loads((project/'upstream.lock.json').read_text(encoding='utf-8'))
    manifest=json.loads((bundle/'source-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('upstreams')!=lock:raise ValueError('Source bundle upstreams differ from the current lock')
    expected={name+'-'+item['commit']+'.tar.gz' for name,item in lock.items()}|{'upstream.lock.json','host-dmr-only.patch','build-dmr.py'}
    if set(manifest.get('sha256',{}))!=expected:raise ValueError('Source bundle file list differs')
    for name,digest in manifest['sha256'].items():
        path=bundle/name
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('Source bundle digest mismatch: '+name)
    for name,path in (('upstream.lock.json',project/'upstream.lock.json'),('host-dmr-only.patch',project/'patches/host-dmr-only.patch'),('build-dmr.py',project/'scripts/build-dmr.py')):
        if (bundle/name).read_bytes()!=path.read_bytes():raise ValueError('Bundled build input differs: '+name)
    return {'passed':True,'source_files':len(expected),'upstreams':lock}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('bundle',type=Path);parser.add_argument('project',type=Path)
    args=parser.parse_args();print(json.dumps(verify(args.bundle,args.project),indent=2))
