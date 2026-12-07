"""Personal Wi-Fi profiles through NetworkManager; secrets stay in root-only keyfiles."""
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

ROOT=Path('/etc/NetworkManager/system-connections')


def validate(data):
    if not isinstance(data,dict) or set(data)-{'ssid','password','hidden'}:raise ValueError('Wi-Fi 配置字段错误')
    ssid=data.get('ssid');password=data.get('password');hidden=data.get('hidden',False)
    if not isinstance(ssid,str) or not 1<=len(ssid.encode('utf-8'))<=32 or any(ord(c)<32 for c in ssid):raise ValueError('SSID 须为 1–32 字节')
    if not isinstance(password,str) or any(c in password for c in '\r\n\0') or not (8<=len(password.encode('utf-8'))<=63 or bool(re.fullmatch('[0-9a-fA-F]{64}',password))):raise ValueError('仅支持 WPA/WPA2 个人网络：密码须为 8–63 字节或 64 位十六进制 PSK')
    if type(hidden) is not bool:raise ValueError('隐藏网络选项错误')
    return {'ssid':ssid,'password':password,'hidden':hidden}


def profile(data):
    data=validate(data)
    identity=str(uuid.uuid5(uuid.NAMESPACE_URL,'dmr-desk-wifi:'+data['ssid']))
    # SSID byte arrays avoid GKeyFile string/list ambiguity, including literal semicolons.
    ssid=';'.join(str(b) for b in data['ssid'].encode('utf-8'))+';'
    password=data['password'].replace('\\','\\\\').replace(' ','\\s').replace('\t','\\t')
    text='[connection]\nid=DMR-WiFi-'+identity[:8]+'\nuuid='+identity+'\ntype=wifi\nautoconnect=true\n\n[wifi]\nmode=infrastructure\nssid='+ssid+'\nhidden='+str(data['hidden']).lower()+'\n\n[wifi-security]\nkey-mgmt=wpa-psk\npsk='+password+'\n\n[ipv4]\nmethod=auto\n\n[ipv6]\nmethod=auto\n'
    return identity,text


def split_fields(line):
    fields=[];part='';escaped=False
    for char in line:
        if escaped:part+=char;escaped=False
        elif char=='\\':escaped=True
        elif char==':':fields.append(part);part=''
        else:part+=char
    fields.append(part)
    return fields


def command(args,timeout=10):
    return subprocess.run(['nmcli',*args],capture_output=True,text=True,timeout=timeout,check=True,env={**os.environ,"LC_ALL":"C.UTF-8"})


def status():
    try:
        output=command(['-t','-f','IN-USE,SSID,SIGNAL,SECURITY','device','wifi','list','--rescan','no']).stdout
        networks=[];seen=set()
        for line in output.splitlines():
            fields=split_fields(line)
            if len(fields)!=4 or not fields[1] or fields[1] in seen:continue
            seen.add(fields[1]);networks.append({'active':fields[0]=='*','ssid':fields[1],'signal':int(fields[2]),'security':fields[3]})
        devices=command(['-t','-f','DEVICE,TYPE,STATE','device','status']).stdout
        radio=command(['-t','-f','WIFI','general']).stdout.strip()=='enabled'
        try:country=json.loads(Path('/etc/mmdvm-dmr/WifiCountry.json').read_text()).get('country','')
        except (OSError,ValueError):country=''
        return {'ok':True,'networks':networks,'devices':[split_fields(line) for line in devices.splitlines()],'radio_enabled':radio,'country':country}
    except (OSError,ValueError,subprocess.SubprocessError):
        return {'ok':False,'error':'无法读取 NetworkManager / Wi-Fi 接口状态'}


def scan():
    try:command(['device','wifi','rescan'],timeout=15)
    except (OSError,subprocess.SubprocessError):return {'ok':False,'error':'Wi-Fi 扫描失败，请检查无线接口或稍后重试'}
    return status()


def connect(data,root=ROOT):
    from .control import write_atomic
    identity,text=profile(data)
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    path=root/('dmr-wifi-'+identity+'.nmconnection')
    before=path.read_bytes() if path.exists() else None
    previous=[]
    try:
        for line in command(['-t','-f','UUID,TYPE','connection','show','--active']).stdout.splitlines():
            fields=split_fields(line)
            if len(fields)==2 and fields[1] in ('802-11-wireless','wifi') and re.fullmatch('[0-9a-f-]{36}',fields[0]):previous.append(fields[0])
        write_atomic(path,text.encode('utf-8'),0o600)
        command(['connection','load',str(path)])
        command(['--wait','20','connection','up','uuid',identity],timeout=23)
        return {'ok':True,'password_saved':True,'message':'Wi-Fi 配置已保存并连接；若地址变化，请在路由器查看新地址。'}
    except (OSError,subprocess.SubprocessError):
        if before is not None:
            write_atomic(path,before,0o600)
            try:command(['connection','load',str(path)])
            except (OSError,subprocess.SubprocessError):pass
        else:
            try:command(['connection','delete','uuid',identity])
            except (OSError,subprocess.SubprocessError):pass
            path.unlink(missing_ok=True)
        for old in previous:
            try:command(['--wait','10','connection','up','uuid',old],timeout=13)
            except (OSError,subprocess.SubprocessError):pass
        return {'ok':False,'error':'Wi-Fi 连接失败，已恢复之前的配置；请核对 SSID、密码和信号。'}
