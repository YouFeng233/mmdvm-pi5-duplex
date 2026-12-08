#!/usr/bin/env python3
"""Create a new corresponding-source directory from verified pinned upstreams."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil

spec=importlib.util.spec_from_file_location('source_bundle',Path(__file__).with_name('verify-source-bundle.py'))
verifier=importlib.util.module_from_spec(spec);spec.loader.exec_module(verifier)


def prepare(upstream_bundle,project,output,experimental_rf_privacy=False):
    upstream_bundle=Path(upstream_bundle);project=Path(project);output=Path(output)
    verifier.verify(upstream_bundle,project)
    manifest=json.loads((upstream_bundle/'source-manifest.json').read_text(encoding='utf-8'))
    inputs={name:upstream_bundle/name for name in manifest['sha256']}
    if experimental_rf_privacy:inputs.update({name:project/name for name in verifier.PRIVACY_FILES})
    for name,path in inputs.items():
        if path.is_symlink() or not path.is_file():raise ValueError('Expected regular source input: '+name)
    output.mkdir(parents=True,exist_ok=False)
    for name,path in inputs.items():
        destination=output/name;destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,destination)
    result={'upstreams':manifest['upstreams'],'experimental_rf_privacy':experimental_rf_privacy,
        'sha256':{name:hashlib.sha256((output/name).read_bytes()).hexdigest() for name in sorted(inputs)}}
    (output/'source-manifest.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    return verifier.verify(output,project,experimental_rf_privacy)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upstream-bundle',type=Path,required=True)
    parser.add_argument('--project',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--experimental-rf-privacy',action='store_true')
    args=parser.parse_args()
    print(json.dumps(prepare(args.upstream_bundle,args.project,args.output,args.experimental_rf_privacy),indent=2))
