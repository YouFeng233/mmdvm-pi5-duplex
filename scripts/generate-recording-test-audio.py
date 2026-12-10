#!/usr/bin/env python3
"""Offline synthetic decoder vectors and PCM WAV, never live capture or install."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import os
import shlex
import subprocess
import sys
import wave

def generate(output):
    project=Path(__file__).resolve().parents[1]
    output.mkdir(parents=True,exist_ok=False) # Never overwrite an existing dataset.
    spec=importlib.util.spec_from_file_location('decoder_builder',project/'scripts/build-recording-decoder.py')
    builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
    builder.build(output) # Verifies pinned upstream source bytes before compiling.
    vendor=project/'vendor/mbelib';fec=project/'vendor/radiofoundry-ambe'
    compiler=shlex.split(os.environ.get('CC','cc'))
    executable=output/'decoder-test';vectors=output/'synthetic-voice.ambe'
    subprocess.run([*compiler,'-std=gnu99','-O2','-I'+str(vendor),'-I'+str(fec),
                    str(project/'scripts/test-fixtures/recording-decoder-test.c'),
                    str(project/'native/recording/decoder.c'),str(fec/'ambeFec.c'),
                    *[str(vendor/name) for name in ('ambe3600x2450.c','mbelib.c','ecc.c')],
                    '-lm','-o',str(executable)],check=True)
    subprocess.run([str(executable),str(vectors)],check=True)
    sys.path.insert(0,str(project/'dashboard'))
    from dmr_dashboard.recording_audio import Decoder
    data=vectors.read_bytes()
    if len(data)!=120*9:raise ValueError('Unexpected synthetic vector length')
    with Decoder(output/'libdmr-audio.so') as decoder:
        pcm=b''.join(decoder.frame(data[offset:offset+9])[0] for offset in range(0,len(data),9))
    if len(pcm)!=38400 or pcm==bytes(38400):raise ValueError('Synthetic decoder did not produce PCM')
    path=output/'synthetic-voice.wav'
    with wave.open(str(path),'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(8000);wav.writeframes(pcm)
    report={'scope':'Offline synthetic voiced parameters, not intelligible handset speech or RF acceptance',
            'frames':120,'seconds':2.4,'wav_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    (output/'synthetic-result.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True)
    return path

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    generate(parser.parse_args().output.resolve())
