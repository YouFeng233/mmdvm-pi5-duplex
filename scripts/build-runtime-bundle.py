#!/usr/bin/env python3
"""Build a signed frozen-runtime package from a new offline factory tree; never install it."""
import argparse
import json
from pathlib import Path
from runtime_bundle import build

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--factory-root',type=Path,required=True,help='New offline tree prepared with install-update-runtime.py')
    parser.add_argument('--signing-key',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--version',required=True)
    parser.add_argument('--sequence',type=int,required=True,help='Independent frozen-runtime sequence; not the application release sequence')
    parser.add_argument('--targets',type=Path,required=True,help='Explicit JSON hardware, architecture and OS target list')
    args=parser.parse_args()
    print(json.dumps(build(args.factory_root,args.signing_key,args.output,args.version,args.sequence,json.loads(args.targets.read_text()))))