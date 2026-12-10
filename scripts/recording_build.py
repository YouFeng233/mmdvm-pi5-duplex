"""Offline recording build provenance and complete corresponding source inputs."""
import hashlib
import json
import os
from pathlib import Path
import stat
import struct

MAX_FILE=16*1024*1024
MBELIB_FILES={'COPYRIGHT','README.md','mbelib.h','mbelib.c','mbelib_const.h','ecc.c','ecc_const.h','ambe3600x2450.c','ambe3600x2450_const.h'}
FEC_FILES={'LICENSE','ambeFec.c','ambeFec.h'}
OWN_FILES=('native/recording/decoder.c','native/recording/README.md','native/recording/GPL-2.0.txt',
           'scripts/build-recording-decoder.py','scripts/recording_build.py')

def digest(data):return hashlib.sha256(data).hexdigest()

def read(path,limit=MAX_FILE):
    path=Path(path)
    # Build inputs must never collect files through linked directories.
    if any(p.is_symlink() for p in (path,*path.parents)):raise ValueError('Linked build input refused')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0<=info.st_size<=limit:raise ValueError('Unbounded build input')
        value=os.read(fd,limit+1)
        after=os.fstat(fd)
        if len(value)!=info.st_size or (info.st_size,info.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Build input changed')
        return value
    finally:os.close(fd)

def load(data):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate build metadata key')
            result[key]=value
        return result
    return json.loads(data,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Non-finite build metadata')))

def source_inputs(project):
    project=Path(project)
    mb_name='vendor/mbelib/provenance.json';fec_name='vendor/radiofoundry-ambe/provenance.json'
    inputs={name:read(project/name) for name in (*OWN_FILES,mb_name,fec_name,
            'vendor/radiofoundry-ambe/AUTHORS','vendor/radiofoundry-ambe/README.md')}
    mb=load(inputs[mb_name]);fec=load(inputs[fec_name])
    if (not isinstance(mb,dict) or not isinstance(fec,dict) or not isinstance(mb.get('files'),dict) or not isinstance(fec.get('sha256'),dict)
        or set(mb['files'])!=MBELIB_FILES or set(fec['sha256'])!=FEC_FILES):raise ValueError('Unknown decoder source set')
    for base,entries in (('vendor/mbelib',mb['files']),('vendor/radiofoundry-ambe',fec['sha256'])):
        for name,expected in entries.items():
            relative=base+'/'+name;value=read(project/relative)
            if digest(value)!=expected:raise ValueError('Decoder source differs from pinned bytes: '+relative)
            inputs[relative]=value
    return inputs

def elf_architecture(data):
    if len(data)<64 or data[:7]!=b'\x7fELF\x02\x01\x01' or struct.unpack_from('<H',data,16)[0]!=3 or struct.unpack_from('<I',data,20)[0]!=1:
        raise ValueError('Expected a little-endian ELF64 shared decoder')
    machine=struct.unpack_from('<H',data,18)[0]
    if machine not in (183,62):raise ValueError('Unsupported decoder ELF architecture')
    return {183:'aarch64',62:'x86_64'}[machine]

def verify_build(project,artifacts,architecture='aarch64'):
    artifacts=Path(artifacts);library=read(artifacts/'libdmr-audio.so');meta=load(read(artifacts/'build-result.json',131072))
    inputs=source_inputs(project);expected={name:digest(data) for name,data in inputs.items()}
    if (not isinstance(meta,dict) or type(meta.get('schema')) is not int or meta['schema']!=1
        or type(meta.get('abi')) is not int or meta['abi']!=1 or meta.get('native_abi_probe') is not True
        or meta.get('architecture')!=architecture or elf_architecture(library)!=architecture
        or meta.get('sha256')!=digest(library) or meta.get('source_sha256')!=expected
        or meta.get('mbelib_commit')!=load(inputs['vendor/mbelib/provenance.json'])['commit']):
        raise ValueError('Recording build provenance differs from current source or target')
    return library,meta,inputs
