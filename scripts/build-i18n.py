#!/usr/bin/env python3
"""Embed the reviewed language catalog in the zero-dependency browser script."""
import argparse,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');args=p.parse_args()
static=Path(__file__).resolve().parents[1]/'dashboard/dmr_dashboard/static'
catalog=json.loads((static/'i18n-en.json').read_text(encoding='utf-8'))
assert all(isinstance(k,str) and isinstance(v,str) and v for k,v in catalog.items())
path=static/'i18n.js';original=path.read_text(encoding='utf-8');prefix=' const english = ';suffix=';\n const allowed = '
start=original.index(prefix)+len(prefix);end=original.index(suffix,start)
try:json.loads(original[start:end])
except ValueError:raise SystemExit('Inline language additions must be merged into i18n-en.json before building; refusing to discard them')
updated=original[:start]+json.dumps(catalog,ensure_ascii=False,separators=(',',':'))+original[end:]
if args.check:
 if original!=updated:raise SystemExit('i18n.js is out of date; run scripts/build-i18n.py')
else:path.write_text(updated,encoding='utf-8',newline='\n')
print('Language catalog verified:',len(catalog),'messages')
