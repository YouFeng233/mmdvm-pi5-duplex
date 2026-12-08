#!/usr/bin/env python3
"""Sign a channel pointer to an already signed, immutable application bundle."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dashboard'))
from dmr_dashboard.release_index import build_index
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--bundle',type=Path,required=True)
parser.add_argument('--signing-key',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--bundle-url',required=True)
parser.add_argument('--channel',choices=('stable','preview'),required=True)
parser.add_argument('--validity-days',type=int,default=30)
args=parser.parse_args()
print(json.dumps(build_index(args.bundle,args.signing_key,args.output,args.bundle_url,args.channel,validity_days=args.validity_days)))
