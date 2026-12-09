"""Fixed APT maintenance within the installed Debian release; no distribution upgrade."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time
import uuid
from . import update_bundle as bundles
from .app_transaction import _atomic_json,_identifier
from .device_profile import inventory
from .maintenance import configuration_lock

PACKAGE=re.compile(r'[a-z0-9][a-z0-9+.-]*(?::arm64)?')
VERSION=re.compile(r'[A-Za-z0-9.+:~_-]{1,160}')
SAFE=['-o','Acquire::AllowInsecureRepositories=false','-o','Acquire::AllowDowngradeToInsecureRepositories=false','-o','APT::Get::AllowUnauthenticated=false']
DEBIAN_KEYS=frozenset(('/usr/share/keyrings/debian-archive-keyring.gpg','/usr/share/keyrings/debian-archive-keyring.pgp'))
SOURCES={
 'https://repository.netdata.cloud/repos/stable/debian':({'trixie/'},'/usr/share/keyrings/netdata-archive-keyring.gpg'),
 'http://deb.debian.org/debian':({'trixie','trixie-updates'},DEBIAN_KEYS),
 'https://deb.debian.org/debian':({'trixie','trixie-updates'},DEBIAN_KEYS),
 'http://deb.debian.org/debian-security':({'trixie-security'},DEBIAN_KEYS),
 'https://deb.debian.org/debian-security':({'trixie-security'},DEBIAN_KEYS),
 'http://archive.raspberrypi.com/debian':({'trixie'},'/usr/share/keyrings/raspberrypi-archive-keyring.pgp'),
 'https://archive.raspberrypi.com/debian':({'trixie'},'/usr/share/keyrings/raspberrypi-archive-keyring.pgp'),
 'https://pkgs.tailscale.com/stable/debian':({'trixie'},'/usr/share/keyrings/tailscale-archive-keyring.gpg'),
 'https://pkg.cloudflare.com/cloudflared':({'any'},'/usr/share/keyrings/cloudflare-main.gpg')}


def _base(root):return bundles._under(root,'var/lib/dmr-updates')


def _json_file(root,name,limit=1024*1024):
    return bundles._json(bundles._read_regular(bundles._under(root,'var/lib/dmr-updates/'+name),limit,trusted=True,secret=True))


def validate_sources(root):
    device=inventory(root)
    if (device['architecture']!='arm64' or device['os_id']!='debian' or device['os_major']!='13' or device['os_codename']!='trixie'
        or not any(x in device['compatible'] for x in ('raspberrypi,5-model-b','raspberrypi,4-model-b'))):raise ValueError('当前硬件或系统未通过系统维护适配')
    def check(uri,suites,key):
        expected=SOURCES.get(uri.rstrip('/'))
        if expected is None or not set(suites)<=expected[0] or not suites or key not in ({expected[1]} if isinstance(expected[1],str) else expected[1]):raise ValueError('软件源不属于当前系统稳定渠道；未执行升级')
        bundles._read_regular(Path(root)/key.lstrip('/'),1024*1024,trusted=True)
    entries=0
    paths=[Path(root)/'etc/apt/sources.list',*sorted((Path(root)/'etc/apt/sources.list.d').glob('*.list')),*sorted((Path(root)/'etc/apt/sources.list.d').glob('*.sources'))]
    for path in paths:
        if not path.exists():continue
        text=bundles._read_regular(path,65536,trusted=True).decode('utf-8')
        if path.suffix=='.sources':
            blocks=[{}]
            for line in text.splitlines():
                if not line.strip():
                    if blocks[-1]:blocks.append({})
                    continue
                if line.lstrip().startswith('#'):continue
                if line[:1].isspace() or ':' not in line:raise ValueError('不支持的软件源格式')
                key,value=line.split(':',1)
                if key in blocks[-1]:raise ValueError('重复的软件源字段')
                blocks[-1][key]=value.strip()
            for item in blocks:
                if not item or item.get('Enabled','yes')=='no':continue
                if set(item)-{'Types','URIs','Suites','Components','Signed-By','Architectures','Enabled'}:raise ValueError('不支持的软件源选项')
                if not item.get('Types') or not set(item['Types'].split())<={'deb','deb-src'}:raise ValueError('不支持的软件源类型')
                if item.get('Architectures') not in (None,'arm64','arm64 all'):raise ValueError('软件源架构不匹配')
                for uri in item.get('URIs','').split():check(uri,item.get('Suites','').split(),item.get('Signed-By'));entries+=1
        else:
            for line in text.splitlines():
                parts=shlex.split(line,comments=True)
                if not parts:continue
                if len(parts)<5 or parts[0] not in ('deb','deb-src'):raise ValueError('不支持的软件源格式')
                options=[]
                while len(parts)>1 and (parts[1].startswith('[') or options and not options[-1].endswith(']')):options.append(parts.pop(1))
                opts=' '.join(options)
                if not opts.startswith('[') or not opts.endswith(']'):raise ValueError('软件源必须指定签名密钥')
                fields=dict(x.split('=',1) for x in opts[1:-1].split())
                if set(fields)-{'signed-by','arch'} or fields.get('arch') not in (None,'arm64'):raise ValueError('不支持的软件源选项')
                check(parts[1],[parts[2]],fields.get('signed-by'));entries+=1
    if not entries:raise ValueError('没有可用的稳定软件源')
    return device


def parse_changes(text):
    result=[]
    for line in text.splitlines():
        if line.startswith(('Remv ','Purg ')):raise ValueError('升级需要删除软件包，请使用完整镜像维护')
        if not line.startswith('Inst '):continue
        match=re.fullmatch(r'Inst ([^ ]+)(?: \[([^\]]+)\])? \(([^ ]+) .*\)',line)
        if not match or not PACKAGE.fullmatch(match[1]) or not VERSION.fullmatch(match[3]):raise ValueError('软件包计划格式无效')
        if match[1].split(':')[0]=='base-files' and match[3].split(':')[-1].split('.')[0]!='13':raise ValueError('发行版大版本变化需要全新刷机')
        result.append({'package':match[1],'version':match[3],'previous':match[2]})
    if len(result)>512 or len({x['package'] for x in result})!=len(result):raise ValueError('软件包计划过大或重复')
    return result


def _run(root,args,runner=None,timeout=120):
    if runner is None and Path(root)!=Path('/'):raise ValueError('APT fixture requires an explicit runner')
    value=(runner or subprocess.run)(args,check=True,capture_output=True,text=True,timeout=timeout,
         env={**os.environ,'LC_ALL':'C','LANG':'C','DEBIAN_FRONTEND':'noninteractive','NEEDRESTART_MODE':'l'})
    if len(value.stdout)>4*1024*1024:raise ValueError('维护输出过大')
    return value.stdout


def _fingerprint(root,runner):
    value=_run(root,['/usr/bin/dpkg-query','-W','-f=${binary:Package}\t${Version}\t${Architecture}\t${db:Status-Abbrev}\n'],runner)
    return hashlib.sha256(value.encode()).hexdigest()


def _load_plan(root,identifier):
    _identifier(identifier);value=_json_file(root,'system-plan.json')
    if (not isinstance(value,dict) or set(value)!={'schema','plan_id','created_at','expires_at','device','packages','installed_sha256','reboot_expected'}
        or type(value['schema']) is not int or value['schema']!=1 or value['plan_id']!=identifier or type(value['created_at']) is not int
        or type(value['expires_at']) is not int or value['expires_at']-value['created_at']!=1800
        or not isinstance(value['installed_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',value['installed_sha256'])
        or type(value['reboot_expected']) is not bool or not isinstance(value['device'],dict)
        or set(value['device'])!={'compatible','architecture','os_id','os_major','os_codename'} or not isinstance(value['packages'],list)
        or len(value['packages'])>512):raise ValueError('维护计划无效')
    for item in value['packages']:
        if (not isinstance(item,dict) or set(item)!={'package','version','previous'} or not isinstance(item['package'],str)
            or not PACKAGE.fullmatch(item['package']) or not isinstance(item['version'],str) or not VERSION.fullmatch(item['version'])
            or item['previous'] is not None and (not isinstance(item['previous'],str) or not VERSION.fullmatch(item['previous']))):raise ValueError('维护软件包字段无效')
    if len({v['package'] for v in value['packages']})!=len(value['packages']):raise ValueError('维护计划重复')
    return value


def read_job(root):
    path=_base(root)/'system-job.json'
    if not os.path.lexists(path):return None
    value=_json_file(root,'system-job.json',4096)
    if (not isinstance(value,dict) or set(value)!={'schema','plan_id','phase','updated_at','reboot_required','boot_id'} or type(value['schema']) is not int or value['schema']!=1
        or value['phase'] not in ('planning','planned','downloading','installing','succeeded','failed','needs_attention')
        or type(value['updated_at']) is not int or type(value['reboot_required']) is not bool
        or value['boot_id'] is not None and (not isinstance(value['boot_id'],str) or not re.fullmatch('[0-9a-f-]{36}',value['boot_id']))):raise ValueError('系统维护状态无效')
    _identifier(value['plan_id']);return value


def busy_or_dirty(root):
    try:
        job=read_job(root)
        return bool(job and job['phase'] in ('planning','downloading','installing','needs_attention'))
    except (OSError,ValueError):return True


def _boot_id(root):
    try:return (Path(root)/'proc/sys/kernel/random/boot_id').read_text().strip()
    except OSError:return None


def _save(root,identifier,phase,reboot=False):
    _atomic_json(_base(root)/'system-job.json',{'schema':1,'plan_id':identifier,'phase':phase,'updated_at':int(time.time()),'reboot_required':reboot,'boot_id':_boot_id(root)})


def plan(root=Path('/'),*,runner=None):
    root=bundles._device_root(root)
    with configuration_lock(root/'run/lock/dmr-updates.lock'):
        base=_base(root);base.mkdir(parents=True,exist_ok=True,mode=0o700)
        if any(os.path.lexists(base/x) for x in ('job.json','pending.json')):raise ValueError('请先恢复软件更新任务')
        old=read_job(root)
        if old and old['phase'] in ('installing','needs_attention'):raise ValueError('请先处理未完成的系统维护')
        identifier=uuid.uuid4().hex;device=validate_sources(root);_save(root,identifier,'planning')
        try:
            if _run(root,['/usr/bin/dpkg','--audit'],runner).strip():raise ValueError('已有未完成的软件包配置，请先处理')
            _run(root,['/usr/bin/apt-get',*SAFE,'check'],runner)
            _run(root,['/usr/bin/apt-get',*SAFE,'update','-o','APT::Update::Error-Mode=any'],runner,180)
            validate_sources(root)
            changes=parse_changes(_run(root,['/usr/bin/apt-get',*SAFE,'--simulate','--no-remove','--with-new-pkgs','upgrade'],runner))
            created=int(time.time())
            value={'schema':1,'plan_id':identifier,'created_at':created,'expires_at':created+1800,'device':{k:device[k] for k in ('compatible','architecture','os_id','os_major','os_codename')},
                   'packages':changes,'installed_sha256':_fingerprint(root,runner),'reboot_expected':any(x['package'].startswith(('linux-','raspberrypi-','raspi-firmware','libc6','systemd')) for x in changes)}
            _atomic_json(base/'system-plan.json',value);_save(root,identifier,'planned');return value
        except Exception:_save(root,identifier,'failed');raise


def install(root,identifier,*,runner=None,capability_probe=None):
    root=bundles._device_root(root)
    with configuration_lock(root/'run/lock/dmr-updates.lock'):
        base=_base(root)
        if any(os.path.lexists(base/x) for x in ('job.json','pending.json')):raise ValueError('请先恢复软件更新任务')
        value=_load_plan(root,identifier);device=validate_sources(root)
        if any(device[k]!=v for k,v in value['device'].items()):raise ValueError('设备或系统身份已变化，请重新检查')
        old=read_job(root);resuming=old and old['plan_id']==identifier and old['phase'] in ('installing','needs_attention')
        if not resuming and (time.time()>=value['expires_at'] or _fingerprint(root,runner)!=value['installed_sha256']):raise ValueError('维护计划已过期或软件包状态变化，请重新检查')
        pins=[p['package']+'='+p['version'] for p in value['packages']]
        if not pins:_save(root,identifier,'succeeded');return {'ok':True,'updated':False,'reboot_required':False}
        if shutil.disk_usage(root).free<1024**3:raise ValueError('系统维护至少需要1GiB空闲空间')
        simulated=parse_changes(_run(root,['/usr/bin/apt-get',*SAFE,'--simulate','--no-remove','install',*pins],runner))
        allowed={(p['package'],p['version']) for p in value['packages']}
        if any((p['package'],p['version']) not in allowed for p in simulated):raise ValueError('依赖计划发生变化，请重新检查')
        _save(root,identifier,'installing' if resuming else 'downloading')
        try:
            _run(root,['/usr/bin/apt-get',*SAFE,'--yes','--download-only','--no-remove','install',*pins],runner,900)
            # Download may refresh metadata through hooks. Recheck exact pins and
            # release policy before any package or kernel writes.
            validate_sources(root)
            check=parse_changes(_run(root,['/usr/bin/apt-get',*SAFE,'--simulate','--no-remove','install',*pins],runner))
            if any((p['package'],p['version']) not in allowed for p in check):raise ValueError('依赖计划发生变化，请重新检查')
            if not resuming and _fingerprint(root,runner)!=value['installed_sha256']:raise ValueError('软件包状态已变化，请重新检查')
            from .config_snapshot import create_snapshot
            if capability_probe is None and root==Path('/'):
                from .update_worker import controller_capabilities
                capability_probe=controller_capabilities
            create_snapshot(root,capability_probe=capability_probe)
            _save(root,identifier,'installing')
            _run(root,['/usr/bin/apt-get',*SAFE,'-o','Dpkg::Options::=--force-confold','--yes','--no-download','--no-remove','install',*pins],runner,1800)
            validate_sources(root)
            audit=_run(root,['/usr/bin/dpkg','--audit'],runner)
            if audit.strip():raise ValueError('软件包配置尚未完成')
            _run(root,['/usr/bin/apt-get',*SAFE,'check'],runner)
            reboot=value['reboot_expected'] or (root/'run/reboot-required').exists()
            _save(root,identifier,'succeeded',reboot);return {'ok':True,'updated':True,'reboot_required':reboot}
        except BaseException:
            current=read_job(root)
            dirty=resuming or current and current['phase']=='installing'
            _save(root,identifier,'needs_attention' if dirty else 'failed',bool(value['reboot_expected'] and dirty));raise


def public_status(root):
    try:
        device=validate_sources(root);supported=True
    except (OSError,ValueError):supported=False
    result={'supported':supported,'job':None,'plan':None}
    try:
        result['job']=read_job(root)
        if result['job'] and result['job']['phase']=='succeeded' and result['job']['boot_id'] is not None and _boot_id(root)!=result['job']['boot_id']:
            result['job']['reboot_required']=False
        path=_base(root)/'system-plan.json'
        if os.path.lexists(path):
            raw=_json_file(root,'system-plan.json');value=_load_plan(root,raw.get('plan_id'))
            result['plan']={k:value[k] for k in ('plan_id','created_at','expires_at','packages','reboot_expected')}
    except (OSError,ValueError,AttributeError):result.update(supported=False,error='系统维护状态需要检查')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=('plan','install'));parser.add_argument('plan_id',nargs='?');args=parser.parse_args()
    try:
        result=plan() if args.action=='plan' else install(Path('/'),_identifier(args.plan_id))
        print(json.dumps(result))
    except (OSError,ValueError,subprocess.SubprocessError):raise SystemExit('System maintenance did not complete; check the maintenance state. No distribution upgrade was requested.') from None

if __name__=='__main__':main()
