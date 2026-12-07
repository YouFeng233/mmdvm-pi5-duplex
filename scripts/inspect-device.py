#!/usr/bin/env python3
"""Collect local device evidence without changing settings or opening the modem."""
import sys
sys.dont_write_bytecode = True
import hashlib
import json
import platform
import struct
import subprocess
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

MARKER=Path('/etc/dmr-image.json')
if not MARKER.is_file():
    print(json.dumps({'error':'This checker only runs on the new DMR image; /etc/dmr-image.json is missing.','configuration_changed':False}))
    raise SystemExit(2)

def read(path):
    try:return Path(path).read_text(encoding='utf-8',errors='replace').strip('\0\n ')
    except OSError:return None

def command(args):
    try:
        result=subprocess.run(args,capture_output=True,text=True,timeout=5)
        return {'ok':result.returncode==0,'value':result.stdout.strip()[:4096],'error':result.stderr.strip()[:500]}
    except (OSError,subprocess.TimeoutExpired) as error:
        return {'ok':False,'error':type(error).__name__}

manifest=json.loads(MARKER.read_text(encoding='utf-8'))
model=read('/proc/device-tree/model')
report={'schema':1,'configuration_changed':False,'modem_device_opened':False,
 'image':{k:manifest.get(k) for k in ('name','status','base_release','revision','variant')},
 'machine':{'model':model,'architecture':platform.machine(),'kernel':platform.release()},
 'memory_total_bytes':None,'binaries':{},'services':{},'cooling':[]}
for line in (read('/proc/meminfo') or '').splitlines():
    if line.startswith('MemTotal:'):report['memory_total_bytes']=int(line.split()[1])*1024
for name,key in (('MMDVM-Host','host'),('DMRGateway','gateway')):
    path=Path('/usr/local/bin')/name
    try:
        digest=hashlib.sha256()
        with path.open('rb') as binary:
            header=binary.read(20);digest.update(header)
            for chunk in iter(lambda:binary.read(1024*1024),b''):digest.update(chunk)
        expected=manifest.get('build',{}).get('projects',{}).get(key,{}).get('sha256')
        report['binaries'][name]={'elf64_aarch64':len(header)>=20 and header[:5]==b'\x7fELF\x02' and header[5]==1 and struct.unpack_from('<H',header,18)[0]==183,'sha256':digest.hexdigest(),'matches_manifest':digest.hexdigest()==expected if expected else None}
    except OSError as error:report['binaries'][name]={'error':type(error).__name__}
for unit in ('dmr-dashboard','dmr-control','dmr-oled','dmr-fan','dmr-wifi-country','mosquitto','nginx','mmdvm-dmr-host','mmdvm-dmr-gateway','dmr-ids-update.timer','tailscaled','dmr-cloudflared','ddclient','wayvnc'):
    name=unit if unit.endswith('.timer') else unit+'.service'
    report['services'][name]=command(['systemctl','is-active',name])
report['time']=command(['timedatectl','show','--property=Timezone','--property=NTPSynchronized','--property=NTP'])
report['root_filesystem']=command(['findmnt','--bytes','--json','--target','/','--output','SOURCE,FSTYPE,SIZE,AVAIL'])
for cooling in sorted(Path('/sys/class/thermal').glob('cooling_device*')):
    report['cooling'].append({'type':read(cooling/'type'),'current_state':read(cooling/'cur_state'),'maximum_state':read(cooling/'max_state')})
report['fan_rpm']=[]
for hwmon in sorted(Path('/sys/class/hwmon').glob('hwmon*')):
    if (read(hwmon/'name') or '').strip() in ('pwmfan','pwm-fan'):
        report['fan_rpm'].append(read(hwmon/'fan1_input'))
try:report['oled_status']=json.loads(Path('/run/dmr-oled/status.json').read_text())
except (OSError,ValueError):report['oled_status']={'state':'unknown'}
report['network_devices']=command(['nmcli','-t','-f','DEVICE,TYPE,STATE','device','status'])
report['temperature_millidegrees_c']=read('/sys/class/thermal/thermal_zone0/temp')
report['input_device_names']=[line[9:].strip('"') for line in (read('/proc/bus/input/devices') or '').splitlines() if line.startswith('N: Name=')]
report['uart_device_present']=Path('/dev/ttyAMA0').is_char_device()
report['configured']=Path('/etc/mmdvm-dmr/configured').exists()
try:
    opener=build_opener(ProxyHandler({}))
    with opener.open('http://127.0.0.1:8080/api/state',timeout=3) as response:state=json.load(response)
    modem=state.get('modem') or {}
    report['dashboard']={'reachable':True,'demo':state.get('demo'),'modem_open':modem.get('open'),'modem_description':modem.get('description')}
except Exception as error:report['dashboard']={'reachable':False,'error':type(error).__name__}
report['checks']={'pi5_model':bool(model and model.startswith('Raspberry Pi 5')),'arm64_kernel':platform.machine()=='aarch64','arm64_core_binaries':all(x.get('elf64_aarch64',False) for x in report['binaries'].values()),'core_binaries_match_manifest':all(x.get('matches_manifest') is True for x in report['binaries'].values()),'caller_api_reachable':report['dashboard']['reachable']}
report['manual_checks_still_required']=['Physical HDMI/DSI kiosk output; preset OS account requires no first-user wizard','Actual HDMI/DSI picture, touch alignment and portrait/landscape','VHF/UHF hardware coverage and TS1/TS2 voice/BER','Physical OLED model, address, rotation and Caller display','PoE power and physical fan operation','Own Tailscale/Cloudflare/DDNS/remote-desktop account connectivity']
print(json.dumps(report,indent=2,ensure_ascii=True))