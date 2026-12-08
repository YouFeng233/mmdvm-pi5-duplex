#!/usr/bin/env python3
"""Extract and verify the disposable real-systemd QEMU test result."""
import argparse,hashlib,json,re
from datetime import datetime,timezone
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('serial',type=Path);p.add_argument('output',type=Path);p.add_argument('--qemu-exit',type=int,required=True);a=p.parse_args()
text=a.serial.read_text(encoding='utf-8',errors='replace');records=re.findall(r'DMR_PRIVACY_SYSTEMD_RESULT=(\{[^\r\n]+\})',text)
assert records,'No completed real-systemd record in serial log'
r=json.loads(records[-1]);r['collected_utc']=datetime.now(timezone.utc).isoformat();r['serial_sha256']=hashlib.sha256(a.serial.read_bytes()).hexdigest();r['collector_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();r['qemu_exit_code']=a.qemu_exit;r['shutdown_verified']=a.qemu_exit==0 and 'reboot: Power down' in text and 'Kernel panic' not in text
assert '000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f' not in text
assert 'ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff' not in text
out=a.output;out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps({'passed':r['passed'],'checks':len(r['checks']),'error':r['error'],'shutdown_verified':r['shutdown_verified']}))
assert r['passed'] and r['shutdown_verified']
