#!/bin/sh
# Pinned, offline OLED driver install; does not start or stop any services.
set -eu
[ "$(id -u)" = 0 ]
bundle=${1:?Usage: install-oled-runtime.sh /absolute/path/to/oled-wheels}
[ -f "$bundle/requirements.txt" ] && [ -f "$bundle/manifest.json" ]
[ ! -L /opt/dmr-oled-venv ]
python3 - "$bundle" <<'PY'
import pathlib,json,hashlib,sys
b=pathlib.Path(sys.argv[1]);m=json.loads((b/'manifest.json').read_text())
for item in m.values():
 p=b/item['filename'];assert p.is_file() and not p.is_symlink()
 assert hashlib.sha256(p.read_bytes()).hexdigest()==item['sha256'],p.name
PY
python3 -m venv --system-site-packages /opt/dmr-oled-venv
/opt/dmr-oled-venv/bin/python3 -m pip install --disable-pip-version-check --no-index --no-deps --require-hashes --find-links="$bundle" -r "$bundle/requirements.txt"
/opt/dmr-oled-venv/bin/python3 - <<'PY'
import importlib.metadata,json,pathlib
import PIL,smbus2,cbor2
from luma.oled.device import ssd1306,ssd1309,sh1106,sh1107,ssd1327,ssd1315
versions={name:importlib.metadata.version(name) for name in ['luma.oled','luma.core']}
assert versions=={'luma.oled':'3.16.0','luma.core':'2.6.0'},versions
pathlib.Path('/opt/dmr-oled-venv/dmr-runtime.json').write_text(json.dumps({'versions':versions,'system_site_packages':True},indent=2)+'\n')
print(json.dumps(versions))
PY
chmod -R a+rX /opt/dmr-oled-venv
