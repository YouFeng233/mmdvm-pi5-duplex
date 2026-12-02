#!/usr/bin/python3
"""Boot validation helper, invoked explicitly by QEMU kernel command line only."""
import json
import platform
from pathlib import Path
import subprocess
import time
import urllib.request
import urllib.error

checks={}
for attempt in range(90):
    try:
        with urllib.request.urlopen('http://127.0.0.1:8080/api/state',timeout=2) as response:
            state=json.load(response)
        checks['dashboard_http']=True
        checks['aarch64']=platform.machine()=='aarch64'
        checks['no_demo_calls']=not state['demo'] and not state['history']
        break
    except (OSError, ValueError):
        time.sleep(1)
for name in ('mosquitto','nginx','dmr-dashboard','dmr-control'):
    checks[name]=subprocess.run(['systemctl','is-active','--quiet',name+'.service']).returncode==0
checks['host_waits_for_configuration']=not Path('/etc/mmdvm-dmr/configured').exists() and subprocess.run(['systemctl','is-active','--quiet','mmdvm-dmr-host.service']).returncode!=0
try:
    urllib.request.urlopen('http://127.0.0.1:8080/api/settings',timeout=2)
    checks['settings_need_login']=False
except urllib.error.HTTPError as error:
    checks['settings_need_login']=error.code==401
except OSError:
    checks['settings_need_login']=False
probe="from dmr_dashboard.control import request; r=request('get'); assert r['ok'] and 'hotspot_password' not in r['settings']"
checks['dashboard_user_can_read_control']=subprocess.run(['runuser','-u','dmr-dashboard','--','env','PYTHONPATH=/opt/dmr-dashboard','python3','-B','-c',probe],timeout=50).returncode==0
denied_probe="from dmr_dashboard.control import request; import sys\ntry: request('get')\nexcept PermissionError: sys.exit(0)\nsys.exit(1)"
checks['private_control_rejects_screen_user']=subprocess.run(['runuser','-u','dmr-screen','--','env','PYTHONPATH=/opt/dmr-dashboard','python3','-B','-c',denied_probe],timeout=50).returncode==0
checks['identity_timer']=subprocess.run(['systemctl','is-active','--quiet','dmr-ids-update.timer']).returncode==0
checks['control_socket']=Path('/run/dmr-control/control.sock').is_socket()
checks['arm64_userspace']=subprocess.check_output(['dpkg','--print-architecture'],text=True).strip()=='arm64'
result={'environment':'QEMU raspi4b compatibility boot; not Pi 5 hardware validation','checks':checks,'passed':all(checks.values()),'kernel':platform.release()}
print('DMR_BOOT_SELFTEST='+json.dumps(result),flush=True)
Path('/run/dmr-boot-selftest.json').write_text(json.dumps(result))
raise SystemExit(0 if result['passed'] else 1)