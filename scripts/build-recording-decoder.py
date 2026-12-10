#!/usr/bin/env python3
"""Build the offline AMBE+2 decoder; never install it or enable recording."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from recording_build import source_inputs,digest,elf_architecture

def build(output):
    project = Path(__file__).resolve().parents[1]
    vendor = project / 'vendor/mbelib'
    fec = project / 'vendor/radiofoundry-ambe'
    inputs=source_inputs(project)
    provenance=json.loads(inputs['vendor/mbelib/provenance.json'])
    output.mkdir(parents=True, exist_ok=True)
    library = output/'libdmr-audio.so'
    if os.path.lexists(library) or os.path.lexists(output/'build-result.json'):
        raise FileExistsError('A new decoder output directory is required')
    compiler = shlex.split(os.environ.get('CC', 'cc'))
    command = compiler + [
        '-std=gnu99', '-O2', '-fPIC', '-fvisibility=hidden',
        '-ffile-prefix-map='+str(project.resolve())+'=.',
        '-fstack-protector-strong', '-D_FORTIFY_SOURCE=2',
        '-Wl,-z,relro,-z,now', '-Wl,--no-undefined', '-shared',
        '-I'+str(vendor), '-I'+str(fec),
        str(project/'native/recording/decoder.c'), str(fec/'ambeFec.c'),
        *[str(vendor/name) for name in ('ambe3600x2450.c', 'mbelib.c', 'ecc.c')],
        '-lm', '-o', str(library)]
    subprocess.run(command, check=True)
    # Native execution proves that the declared ABI is available, rather than
    # trusting the build host's architecture name or an ELF filename.
    architecture=elf_architecture(library.read_bytes())
    actual=ctypes.CDLL(str(library.resolve()))
    actual.dmr_audio_abi.restype=ctypes.c_uint
    if actual.dmr_audio_abi()!=1:raise ValueError('Unsupported built decoder ABI')
    for name in ('dmr_audio_new','dmr_audio_free','dmr_audio_decode'):getattr(actual,name)
    if source_inputs(project)!=inputs:raise ValueError('Decoder inputs changed during compilation')
    result = {'schema':1,'architecture':architecture, 'abi': 1,'native_abi_probe':True,
              'sha256': digest(library.read_bytes()),
              'source_sha256':{name:digest(data) for name,data in inputs.items()},
              'mbelib_commit': provenance['commit'],
              'compiler': subprocess.check_output(compiler+['--version'], text=True).splitlines()[0],
              'scope': 'offline decoder only; recording remains disabled'}
    (output/'build-result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    build(parser.parse_args().output)
