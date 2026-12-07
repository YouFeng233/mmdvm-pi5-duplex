#!/usr/bin/env python3
"""Verify exact pinned ARM64 build provenance before installing into an offline image."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import struct
import tempfile


def verify(artifacts, lock_path, patch_path):
    artifacts=Path(artifacts)
    lock=json.loads(Path(lock_path).read_text(encoding='utf-8'))
    build=json.loads((artifacts/'build-result.json').read_text(encoding='utf-8'))
    if build.get('architecture')!='aarch64':raise ValueError('Core build is not aarch64')
    if build.get('host_patch_sha256')!=hashlib.sha256(Path(patch_path).read_bytes()).hexdigest():raise ValueError('Host patch digest does not match current source')
    if set(lock)!={'host','gateway'} or set(build.get('projects',{}))!=set(lock):raise ValueError('Core build projects differ from lock')
    for name,pinned in lock.items():
        built=build['projects'][name]
        if any(built.get(key)!=value for key,value in pinned.items()):raise ValueError('Core provenance differs from lock: '+name)
        path=artifacts/pinned['binary']
        if not path.is_file() or path.is_symlink():raise ValueError('Expected regular core binary: '+name)
        with path.open('rb') as handle:header=handle.read(64)
        if len(header)<64 or header[:6]!=b'\x7fELF\x02\x01' or struct.unpack_from('<H',header,18)[0]!=183:raise ValueError('Expected ELF64 little-endian AArch64 binary: '+name)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=built.get('sha256'):raise ValueError('Core binary digest mismatch: '+name)
    return build


def install(artifacts,lock_path,patch_path,destination):
    build=verify(artifacts,lock_path,patch_path)
    destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
    for item in build['projects'].values():
        path=destination/item['binary']
        fd,temporary=tempfile.mkstemp(prefix='.'+path.name,dir=destination)
        try:
            with os.fdopen(fd,'wb') as handle:
                handle.write((Path(artifacts)/item['binary']).read_bytes());handle.flush();os.fsync(handle.fileno())
            os.chmod(temporary,0o755);os.replace(temporary,path)
        finally:
            if os.path.exists(temporary):os.unlink(temporary)
    return build


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifacts',type=Path,required=True)
    parser.add_argument('--lock',type=Path,required=True)
    parser.add_argument('--patch',type=Path,required=True)
    parser.add_argument('--destination',type=Path)
    args=parser.parse_args()
    if args.destination:
        if os.environ.get('DMR_IMAGE_BUILD')!='1':parser.error('Installing core binaries requires explicit offline image-build context')
        result=install(args.artifacts,args.lock,args.patch,args.destination)
    else:result=verify(args.artifacts,args.lock,args.patch)
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
