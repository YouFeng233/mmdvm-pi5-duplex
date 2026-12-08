#!/usr/bin/env python3
"""Verify exact pinned ARM64 build provenance before installing into an offline image."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import struct
import tempfile


PRIVACY_CAPABILITIES = {
    'schema': 1, 'rf_privacy_downlink': True, 'experimental': True,
    'algorithm': 'dmra-aes256', 'reverse_decryption': False,
    'privacy_transaction_guard': True,
}
PRIVACY_SOURCES = tuple('native/rf-privacy/'+name+extension
    for extension in ('.cpp', '.hpp')
    for name in ('BurstCipher', 'MiAllocator', 'PrivacySignalling', 'QueueCipher')) + (
    'vendor/radiofoundry-ambe/ambeFec.c', 'vendor/radiofoundry-ambe/ambeFec.h')


def verify_privacy(build, project):
    fields = {'experimental_rf_privacy', 'privacy_patch_sha256', 'native_sha256', 'capabilities'}
    present = fields.intersection(build)
    if project is None:
        if present:raise ValueError('Privacy core requires explicit corresponding source verification')
        return
    if present != fields or build.get('experimental_rf_privacy') is not True:
        raise ValueError('Expected an explicitly experimental privacy core')
    capabilities = build['capabilities']
    if (not isinstance(capabilities, dict) or capabilities != PRIVACY_CAPABILITIES
            or any(type(capabilities.get(k)) is not type(v) for k,v in PRIVACY_CAPABILITIES.items())):
        raise ValueError('Privacy core capabilities differ from required transaction guard')
    project = Path(project)
    patch = project/'patches/host-rf-privacy-experimental.patch'
    if (patch.is_symlink() or not patch.is_file()
            or hashlib.sha256(patch.read_bytes()).hexdigest() != build['privacy_patch_sha256']):
        raise ValueError('Privacy patch digest does not match corresponding source')
    sources = build['native_sha256']
    if not isinstance(sources, dict) or set(sources) != set(PRIVACY_SOURCES):
        raise ValueError('Privacy native source file list differs')
    for name in PRIVACY_SOURCES:
        path = project/name
        if (path.is_symlink() or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest() != sources[name]):
            raise ValueError('Privacy native source digest mismatch: '+name)


def verify(artifacts, lock_path, patch_path, privacy_project=None):
    artifacts=Path(artifacts)
    lock=json.loads(Path(lock_path).read_text(encoding='utf-8'))
    build=json.loads((artifacts/'build-result.json').read_text(encoding='utf-8'))
    verify_privacy(build, privacy_project)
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


def install(artifacts,lock_path,patch_path,destination,privacy_project=None):
    build=verify(artifacts,lock_path,patch_path,privacy_project)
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
    parser.add_argument('--privacy-project',type=Path,help='Require experimental privacy core and verify its corresponding patch/native sources')
    args=parser.parse_args()
    if args.destination:
        if os.environ.get('DMR_IMAGE_BUILD')!='1':parser.error('Installing core binaries requires explicit offline image-build context')
        result=install(args.artifacts,args.lock,args.patch,args.destination,args.privacy_project)
    else:result=verify(args.artifacts,args.lock,args.patch,args.privacy_project)
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
