#!/usr/bin/env python3
"""Build the offline AMBE+2 decoder; never install it or enable recording."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import subprocess

def build(output):
    project = Path(__file__).resolve().parents[1]
    vendor = project / 'vendor/mbelib'
    fec = project / 'vendor/radiofoundry-ambe'
    provenance = json.loads((vendor / 'provenance.json').read_text())
    for name, expected in provenance['files'].items():
        if hashlib.sha256((vendor/name).read_bytes()).hexdigest() != expected:
            raise ValueError('Vocoder source differs from pinned bytes: ' + name)
    fec_manifest = json.loads((fec/'provenance.json').read_text())['sha256']
    for name, expected in fec_manifest.items():
        if hashlib.sha256((fec/name).read_bytes()).hexdigest() != expected:
            raise ValueError('FEC source differs from pinned bytes: ' + name)
    output.mkdir(parents=True, exist_ok=True)
    library = output/'libdmr-audio.so'
    compiler = shlex.split(os.environ.get('CC', 'cc'))
    command = compiler + [
        '-std=gnu99', '-O2', '-fPIC', '-fvisibility=hidden',
        '-fstack-protector-strong', '-D_FORTIFY_SOURCE=2',
        '-Wl,-z,relro,-z,now', '-Wl,--no-undefined', '-shared',
        '-I'+str(vendor), '-I'+str(fec),
        str(project/'native/recording/decoder.c'), str(fec/'ambeFec.c'),
        *[str(vendor/name) for name in ('ambe3600x2450.c', 'mbelib.c', 'ecc.c')],
        '-lm', '-o', str(library)]
    subprocess.run(command, check=True)
    result = {'architecture': platform.machine(), 'abi': 1,
              'sha256': hashlib.sha256(library.read_bytes()).hexdigest(),
              'mbelib_commit': provenance['commit'],
              'compiler': subprocess.check_output(compiler+['--version'], text=True).splitlines()[0],
              'scope': 'offline decoder only; recording remains disabled'}
    (output/'build-result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    build(parser.parse_args().output)
