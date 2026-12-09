"""Read public hardware/software identity and match signed software targets."""
import json
import os
from pathlib import Path
import platform
import re
import shlex

DEFAULT_TARGETS=[{'compatible':'raspberrypi,5-model-b','architecture':'arm64','os_id':'debian','os_major':'13'}]
NATIVE={'MMDVM-Host','DMRGateway'}


def _read(root,name,limit=16384):
    try:
        with (Path(root)/name).open('rb') as stream:return stream.read(limit+1)[:limit]
    except OSError:return b''


def inventory(root=Path('/')):
    root=Path(root)
    def dt(name):
        return _read(root,'sys/firmware/devicetree/base/'+name) or _read(root,'proc/device-tree/'+name)
    compatible=[v.decode('ascii','replace') for v in dt('compatible').split(b'\0') if v][:16]
    model=dt('model').decode('utf-8','replace').strip('\0\r\n')[:160] or None
    revision=dt('system/linux,revision')
    arch=platform.machine().lower();arch='arm64' if arch in ('aarch64','arm64') else arch
    release={}
    for line in _read(root,'etc/os-release').decode('utf-8','replace').splitlines():
        if '=' not in line:continue
        key,value=line.split('=',1)
        if key not in ('ID','VERSION_ID','VERSION_CODENAME','PRETTY_NAME'):continue
        try:parts=shlex.split(value)
        except ValueError:continue
        if len(parts)==1:release[key]=parts[0][:160]
    try:image=json.loads(_read(root,'etc/dmr-image.json'))
    except (ValueError,UnicodeError):image={}
    return {'model':model,'compatible':compatible,'hardware_revision':revision.hex() if len(revision)==4 else None,
            'architecture':arch,'os_id':release.get('ID'),'os_major':release.get('VERSION_ID','').split('.')[0] or None,
            'os_codename':release.get('VERSION_CODENAME'),'os_name':release.get('PRETTY_NAME'),
            'kernel':platform.release(),'image_version':image.get('revision') if isinstance(image,dict) else None}


def validate_profile(value,version):
    if (not isinstance(value,dict) or set(value)!={'schema','version','targets','components'} or type(value['schema']) is not int
        or value['schema']!=1 or value['version']!=version):raise ValueError('Invalid signed software profile')
    targets=value['targets']
    if not isinstance(targets,list) or not 1<=len(targets)<=16:raise ValueError('Invalid hardware targets')
    for item in targets:
        if not isinstance(item,dict) or set(item)!={'compatible','architecture','os_id','os_major'}:raise ValueError('Invalid hardware target')
        if any(not isinstance(v,str) or not re.fullmatch('[a-z0-9,+_.-]{1,100}',v) for v in item.values()):raise ValueError('Invalid hardware target')
        if item['architecture']!='arm64' or not item['os_major'].isdecimal():raise ValueError('Unsupported target architecture')
    components=value['components']
    if not isinstance(components,dict) or set(components) not in (set(),NATIVE):raise ValueError('Core updates require both binaries')
    for entry in components.values():
        if (not isinstance(entry,dict) or set(entry)!={'version','sha256'} or not isinstance(entry['version'],str)
            or not 1<=len(entry['version'])<=160 or any(ord(c)<32 for c in entry['version'])
            or not isinstance(entry['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',entry['sha256'])):raise ValueError('Invalid component version')
    return value


def compatible(profile,device):
    return any(t['compatible'] in device['compatible'] and all(t[k]==device[k] for k in ('architecture','os_id','os_major'))
               for t in profile['targets'])


def require_compatible(profile,root=Path('/')):
    # Historical application bundles were published only for Pi5/Debian13.
    value=profile or {'targets':DEFAULT_TARGETS}
    if not compatible(value,inventory(root)):
        raise ValueError('升级包与本机硬件型号、架构或系统大版本不匹配；未安装')
