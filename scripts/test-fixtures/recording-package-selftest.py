#!/usr/bin/env python3
"""Offline ARM64 package/source/PCM/signature integration; no installation."""
import argparse
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import wave
import zipfile
PROJECT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(PROJECT/'scripts'),str(PROJECT/'dashboard')]
from dmr_dashboard.recording_audio import Decoder
from dmr_dashboard import update_bundle as bundles
from recording_build import read,digest
spec=importlib.util.spec_from_file_location('recording_packager',PROJECT/'scripts/prepare-recording-application.py')
packager=importlib.util.module_from_spec(spec);spec.loader.exec_module(packager)

def main(output):
    if (os.environ.get('DMR_RECORDING_PACKAGE_TEST')!='isolated' or platform.machine() not in ('aarch64','arm64')
        or set(os.listdir('/sys/class/net'))!={'lo'}):raise SystemExit('Requires isolated ARM64 offline package test')
    output.mkdir(parents=True,exist_ok=False);checks={}
    def check(name,value):
        checks[name]=bool(value)
        if not value:raise AssertionError(name)
    def command(args):
        result=subprocess.run(args,capture_output=True,text=True,check=True)
        with (output/'build.log').open('a') as log:log.write(result.stdout+result.stderr)
    decoder=output/'decoder';application=output/'application'
    command([sys.executable,'-B',str(PROJECT/'scripts/generate-recording-test-audio.py'),'--output',str(decoder)])
    prepared=packager.prepare(PROJECT,decoder,application)
    check('real_application_with_component_installer_prepared',prepared['prepared'] and not prepared['installed'] and not prepared['recording_enabled'])
    meta=json.loads((decoder/'build-result.json').read_text())
    check('real_aarch64_elf_and_native_abi_probe',meta['architecture']=='aarch64' and meta['native_abi_probe'] and meta['abi']==1)
    frames=(decoder/'synthetic-voice.ambe').read_bytes()
    with Decoder(application/'vocoder/libdmr-audio.so') as codec:
        pcm=b''.join(codec.frame(frames[n:n+9])[0] for n in range(0,len(frames),9))
    wav=output/'packaged-synthetic.wav'
    with wave.open(str(wav),'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000);audio.writeframes(pcm)
    check('packaged_library_decodes_exact_synthetic_pcm_wav',len(pcm)==38400 and pcm!=bytes(38400) and wav.read_bytes()==(decoder/'synthetic-voice.wav').read_bytes())
    sources=application/'vocoder/source'
    source_manifest=json.loads((sources/'source-manifest.json').read_text())
    check('complete_corresponding_source_hashes_match',all(digest(read(sources/name))==value for name,value in source_manifest['files'].items()))
    check('gpl_isc_mit_notices_included',all((sources/name).is_file() for name in ('native/recording/GPL-2.0.txt','vendor/mbelib/COPYRIGHT','vendor/radiofoundry-ambe/LICENSE')))
    rebuilt=output/'rebuilt'
    command([sys.executable,'-B',str(sources/'scripts/build-recording-decoder.py'),'--output',str(rebuilt)])
    check('bundled_source_rebuilds_byte_identical_shared_library',(rebuilt/'libdmr-audio.so').read_bytes()==(decoder/'libdmr-audio.so').read_bytes())
    private=output/'throwaway-test-key.pem';public=output/'throwaway-test-key.der'
    command(['/usr/bin/openssl','genpkey','-algorithm','ED25519','-out',str(private)]);private.chmod(0o600)
    command(['/usr/bin/openssl','pkey','-in',str(private),'-pubout','-outform','DER','-out',str(public)])
    version=re.search(r'^__version__\s*=\s*"([^"\n]+)"',(application/'__init__.py').read_text(),re.M)[1]
    archive=output/'test-only-application.zip'
    built=bundles.build_bundle(application,private,archive,version,1)
    verified=bundles.verify_bundle(archive,public,0)
    check('test_signature_and_all_payload_hashes_verified',built['signed'] and verified.archive_sha256==built['archive_sha256'])
    required={'dmr_dashboard/vocoder/libdmr-audio.so','dmr_dashboard/vocoder/build-result.json',
              'dmr_dashboard/vocoder/source/native/recording/GPL-2.0.txt','dmr_dashboard/recording-component/install-recording-component.py'}
    check('signed_manifest_covers_decoder_source_license_and_installer',required<=verified.manifest['files'].keys())
    modified=output/'damaged-test-application.zip'
    with zipfile.ZipFile(archive) as source,zipfile.ZipFile(modified,'w') as target:
        for info in source.infolist():
            data=source.read(info.filename)
            if info.filename=='payload/dmr_dashboard/vocoder/libdmr-audio.so':data+=b'synthetic tamper'
            target.writestr(info,data)
    try:bundles.verify_bundle(modified,public,0)
    except bundles.BundleError:check('changed_decoder_rejected_before_staging',True)
    else:check('changed_decoder_rejected_before_staging',False)
    check('no_installed_configuration_or_capture_authorization_created',not (output/'etc').exists() and not (output/'var').exists())
    report={'schema':1,'passed':all(checks.values()),'checks':checks,'prepared':prepared,
            'decoder_sha256':meta['sha256'],'synthetic_wav_sha256':digest(wav.read_bytes()),
            'build_source_sha256':meta['source_sha256'],'signed_manifest_files':len(verified.manifest['files']),
            'scope':'Isolated ARM64 user-mode compilation, actual prepared application, source rebuild, synthetic PCM and throwaway-key signature. No systemd installation, live update, rollback, physical RF or intelligible handset speech acceptance.',
            'release_key_used':False,'release_published':False,'physical_hotspot_changed':False}
    (output/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    main(parser.parse_args().output.resolve())
