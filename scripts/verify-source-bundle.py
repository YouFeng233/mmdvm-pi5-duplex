#!/usr/bin/env python3
"""Validate the corresponding upstream source bundle before placing it in an image."""
import argparse
import hashlib
import json
from pathlib import Path


PRIVACY_FILES = (
    'scripts/build-privacy-host.py', 'scripts/prepare-privacy-host.py',
    'scripts/build-dmr.py', 'patches/host-dmr-only.patch',
    'patches/host-rf-privacy-experimental.patch',
    'vendor/radiofoundry-ambe/ambeFec.c', 'vendor/radiofoundry-ambe/ambeFec.h',
    'vendor/radiofoundry-ambe/LICENSE', 'vendor/radiofoundry-ambe/AUTHORS',
    'vendor/radiofoundry-ambe/provenance.json',
    'vendor/radiofoundry-ambe/signalling-reference.json',
) + tuple('native/rf-privacy/'+name+extension
    for extension in ('.cpp', '.hpp')
    for name in ('BurstCipher', 'MiAllocator', 'PrivacySignalling', 'QueueCipher'))


def verify(bundle,project,experimental_rf_privacy=False):
    bundle=Path(bundle);project=Path(project)
    lock=json.loads((project/'upstream.lock.json').read_text(encoding='utf-8'))
    manifest=json.loads((bundle/'source-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('upstreams')!=lock:raise ValueError('Source bundle upstreams differ from the current lock')
    expected={name+'-'+item['commit']+'.tar.gz' for name,item in lock.items()}|{'upstream.lock.json','host-dmr-only.patch','build-dmr.py'}
    if manifest.get('experimental_rf_privacy', False) is not experimental_rf_privacy:raise ValueError('Source bundle experimental mode differs')
    if experimental_rf_privacy:expected.update(PRIVACY_FILES)
    if set(manifest.get('sha256',{}))!=expected:raise ValueError('Source bundle file list differs')
    for name,digest in manifest['sha256'].items():
        path=bundle/name
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('Source bundle digest mismatch: '+name)
    for name,path in (('upstream.lock.json',project/'upstream.lock.json'),('host-dmr-only.patch',project/'patches/host-dmr-only.patch'),('build-dmr.py',project/'scripts/build-dmr.py')):
        if (bundle/name).read_bytes()!=path.read_bytes():raise ValueError('Bundled build input differs: '+name)
    if experimental_rf_privacy:
        for name in PRIVACY_FILES:
            if (bundle/name).read_bytes() != (project/name).read_bytes():raise ValueError('Bundled privacy input differs: '+name)
    return {'passed':True,'source_files':len(expected),'upstreams':lock,'experimental_rf_privacy':experimental_rf_privacy}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('bundle',type=Path);parser.add_argument('project',type=Path)
    parser.add_argument('--experimental-rf-privacy',action='store_true')
    args=parser.parse_args();print(json.dumps(verify(args.bundle,args.project,args.experimental_rf_privacy),indent=2))
