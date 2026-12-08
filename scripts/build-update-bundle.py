#!/usr/bin/env python3
"""Build a signed ARM64 application update; signing key remains local."""
import argparse
from pathlib import Path
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dashboard'))
from dmr_dashboard.update_bundle import build_bundle

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--application',type=Path,required=True,help='Path to dmr_dashboard runtime source')
parser.add_argument('--signing-key',type=Path,required=True,help='Private Ed25519 PEM file, owner-only access')
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--version',required=True)
parser.add_argument('--sequence',type=int,required=True)
args=parser.parse_args()
print(json.dumps(build_bundle(args.application,args.signing_key,args.output,args.version,args.sequence)))
