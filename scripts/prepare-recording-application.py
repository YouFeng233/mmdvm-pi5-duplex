#!/usr/bin/env python3
"""Prepare a new application tree with verified ARM64 decoder and source/license.

No signing, installation, capture, systemd operations or configuration writes.
An incomplete output is deliberately left marked and cannot be signed.
"""
import argparse
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from recording_build import read,digest,verify_build
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dashboard'))
from dmr_dashboard.update_bundle import _path,MAX_FILES,MAX_TOTAL
from dmr_dashboard.recording_component import EXPECTED
from dmr_dashboard.update_worker import recording_interface
from dmr_dashboard.system_updates import system_interface

COMPONENT_FILES={
    "install-recording-component.py":"scripts/install-recording-component.py",
    "dmr-recording.service":"deploy/systemd/dmr-recording.service",
    "dmr-recording-prepare.service":"deploy/systemd/dmr-recording-prepare.service",
    "dmr-recording.conf":"deploy/dmr-recording.tmpfiles",
}

def prepare(project,decoder,output):
    project=Path(project);output=Path(output)
    application=project/'dashboard/dmr_dashboard'
    if os.path.lexists(output):raise FileExistsError('Application output must not exist')
    if application.resolve() in output.resolve().parents:raise ValueError('Output cannot be inside application source')
    library,meta,inputs=verify_build(project,decoder)
    contents={};visited=0
    for path in application.rglob('*'):
        visited+=1
        if visited>MAX_FILES*2:raise ValueError('Too many application source entries')
        relative=path.relative_to(application)
        if '__pycache__' in relative.parts or path.suffix=='.pyc':continue
        if path.is_symlink():raise ValueError('Application source symlink refused')
        if path.is_dir():continue
        if relative.parts[0] in ('vocoder','recording-component'):raise ValueError('Source tree already contains generated decoder files')
        if relative.name in ('recording.json','metadata.json') or path.suffix.lower() in ('.wav','.ambe','.pcm','.log','.pcap','.pcapng'):
            raise ValueError('Recording data or local configuration refused')
        _path('dmr_dashboard/'+relative.as_posix())
        contents[relative.as_posix()]=read(path)
    if not {'__init__.py','server.py','control.py','recording_audio.py','recording_component.py','recording_service.py','recording_config.py','recording-interface.json','recording-system-interface.json'}<=contents.keys():raise ValueError('Incomplete recording application')
    if not recording_interface(json.loads(contents['recording-interface.json'])):raise ValueError('Recording maintenance interface differs')
    if not system_interface(json.loads(contents['recording-system-interface.json'])):raise ValueError('Recording system maintenance interface differs')
    component={name:read(project/path) for name,path in COMPONENT_FILES.items()}
    for name,expected in EXPECTED.items():
        if component[Path(name).name]!=expected:raise ValueError('Component definitions differ from installer policy')
    for name,data in component.items():contents['recording-component/'+name]=data
    contents['recording-component/manifest.json']=(json.dumps({'schema':1,'sha256':{name:digest(data) for name,data in component.items()}},sort_keys=True)+'\n').encode()
    contents['vocoder/libdmr-audio.so']=library
    contents['vocoder/build-result.json']=(json.dumps(meta,sort_keys=True)+'\n').encode()
    for name,data in inputs.items():contents['vocoder/source/'+name]=data
    source_manifest={name:digest(data) for name,data in sorted(inputs.items())}
    contents['vocoder/source/source-manifest.json']=(json.dumps({'schema':1,'files':source_manifest},sort_keys=True)+'\n').encode()
    contents['vocoder/README.txt']=b'Optional AMBE+2 decoder, ABI 1, AArch64.\nComplete corresponding decoder source and GPL/ISC/MIT notices: source/.\nRebuild offline with: python3 source/scripts/build-recording-decoder.py --output /tmp/new-dmr-decoder\nPreparing this tree does not install or authorize recording.\n'
    for name in contents:_path('dmr_dashboard/'+name)
    if len(contents)>MAX_FILES or sum(map(len,contents.values()))>MAX_TOTAL:raise ValueError('Prepared application exceeds bundle limits')
    output.parent.mkdir(parents=True,exist_ok=True);output.mkdir()
    marker=output/'.recording-build-incomplete';marker.write_bytes(b'Incomplete: do not sign or install.\n')
    for name,data in contents.items():
        path=output/name;path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('xb') as file:file.write(data)
    marker.unlink()
    return {'prepared':True,'architecture':'aarch64','decoder_abi':1,'decoder_sha256':digest(library),
            'source_files':len(inputs),'files':len(contents),'component_installer':'recording-component/install-recording-component.py','installed':False,'recording_enabled':False}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--decoder-build',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True,help='New dmr_dashboard application directory')
    args=parser.parse_args();print(json.dumps(prepare(args.project,args.decoder_build,args.output)))
