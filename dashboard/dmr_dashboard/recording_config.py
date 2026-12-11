# SPDX-License-Identifier: GPL-2.0-or-later
"""Strict recording configuration and fixed local filesystem preparation."""
import copy
import json
import os
from pathlib import Path
import re
import stat
from .update_bundle import _json

DEFAULTS={'format':1,'enabled':False,'directory':'/var/lib/dmr-recordings',
          'previous':[],'limit_bytes':256_000_000,'retention_days':7,
          'min_free_bytes':256*1024**2,'channels':[],'nfs_enabled':False,
          'nfs_directory':'/mnt/nas/dmr-recordings','nfs_source':''}
EDITABLE=frozenset(DEFAULTS)-{'format','previous'}
LOCAL_TYPES=frozenset(('ext4','ext3','ext2','xfs','btrfs','f2fs','zfs','tmpfs','ramfs','overlay'))

def directory(value):
    if (not isinstance(value,str) or not 1<len(value)<=512 or '\x00' in value
        or any(ord(ch)<32 or ord(ch)==127 for ch in value)
        or str(Path(value))!=value or '..' in Path(value).parts
        or not any(Path(base) in Path(value).parents for base in ('/var/lib','/srv','/mnt','/media'))):
        raise ValueError('录音目录须为 /var/lib、/srv、/mnt 或 /media 下独立的绝对路径')
    return value

def archive_target(value):
    """Immutable per-recording destination; validating never touches the NAS."""
    if not isinstance(value,dict) or set(value)!={'directory','source'}:
        raise ValueError('Invalid archive destination')
    directory(value['directory'])
    source=value['source']
    if not isinstance(source,str) or not 0<len(source)<=1024 or any(ord(ch)<32 or ord(ch)==127 for ch in source):
        raise ValueError('Invalid NFS mount source')
    return dict(value)

def valid_channel_target(target,private):
    return (type(target) is int and 0<target<2**24) or (target=='*' and private is False)

def channel_authorized(channels,entry):
    slot,target,private,direction=entry
    if (type(slot) is not int or slot not in (1,2) or type(target) is not int
        or not 0<target<2**24 or type(private) is not bool or direction not in ('RF','NET')):
        return False
    return entry in channels or (private is False and (slot,'*',False,direction) in channels)

def validate(value,*,partial=False):
    if not isinstance(value,dict) or set(value)-(EDITABLE if partial else set(DEFAULTS)):
        raise ValueError('录音配置字段无效')
    result=copy.deepcopy(value if partial else {**DEFAULTS,**value})
    for name in ('enabled','nfs_enabled'):
        if name in result and type(result[name]) is not bool:raise ValueError('录音开关须为布尔值')
    if 'format' in result and (type(result['format']) is not int or result['format']!=1):
        raise ValueError('录音配置版本不支持')
    for name in ('directory','nfs_directory'):
        if name in result:result[name]=directory(result[name])
    for name,minimum,maximum in [('limit_bytes',16*1024**2,1024**4),
                                 ('retention_days',0,3650),('min_free_bytes',16*1024**2,100*1024**3)]:
        if name in result and (type(result[name]) is not int or not minimum<=result[name]<=maximum):
            raise ValueError('录音容量或保留期超出有效范围')
    if 'nfs_source' in result:
        source=result['nfs_source']
        if not isinstance(source,str) or len(source)>1024 or any(ord(ch)<32 or ord(ch)==127 for ch in source):
            raise ValueError('NFS 来源无效')
    if 'channels' in result:
        channels=result['channels']
        if not isinstance(channels,list) or len(channels)>64:raise ValueError('录音授权列表最多64项')
        seen=set()
        for item in channels:
            if (not isinstance(item,dict) or set(item)!={'slot','target','private','direction'}
                or type(item['slot']) is not int or item['slot'] not in (1,2)
                or not valid_channel_target(item['target'],item['private'])
                or type(item['private']) is not bool or item['direction'] not in ('RF','NET')):
                raise ValueError('每项授权需指定时隙、目标、组呼或私呼及方向')
            identity=tuple(item[k] for k in ('slot','target','private','direction'))
            if identity in seen:raise ValueError('录音授权信道重复')
            seen.add(identity)
    if 'previous' in result:
        if not isinstance(result['previous'],list) or len(result['previous'])>16:raise ValueError('历史录音目录过多')
        seen=set()
        for item in result['previous']:
            if not isinstance(item,dict) or set(item)!={'directory','owner'}:raise ValueError('历史录音目录无效')
            directory(item['directory'])
            if not isinstance(item['owner'],str) or not re.fullmatch(r'[0-9a-f]{32}',item['owner']):raise ValueError('历史录音标识无效')
            if item['directory'] in seen:raise ValueError('历史录音目录重复')
            if any(other['owner']==item['owner'] and other['directory']!=item['directory'] for other in result['previous']):raise ValueError('重复的录音目录身份')
            seen.add(item['directory'])
    if not partial:
        if result['enabled'] and not result['channels']:raise ValueError('启用录音前请明确添加授权信道')
        if result['nfs_enabled']:
            if not result['nfs_source']:raise ValueError('启用 NFS 归档前请填写预期挂载来源')
            archive_target({'directory':result['nfs_directory'],'source':result['nfs_source']})
            # The NAS must never hide a registered local recording root, or live
            # inside it. Validation uses strings only, including while NAS is down.
            archive=Path(result['nfs_directory'])
            for name in [result['directory'],*[item['directory'] for item in result['previous']]]:
                local=Path(name)
                if archive==local or archive in local.parents or local in archive.parents:
                    raise ValueError('NFS 归档与本地录音目录不能重叠')
    if len(json.dumps(result,ensure_ascii=False).encode())>16384:raise ValueError('录音配置过大，请减少授权项或历史目录')
    return result

def load(root=Path('/')):
    root=Path(root);path=root/'etc/mmdvm-dmr/recording.json'
    if not os.path.lexists(path):return copy.deepcopy(DEFAULTS)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,'rb') as file:
        info=os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1
            or info.st_mode&0o022 or not 0<info.st_size<=16384):
            raise ValueError('录音配置文件权限无效')
        return validate(_json(file.read(16385)))

def filesystem_type(path,mountinfo=Path('/proc/self/mountinfo')):
    path=Path(path);best=None
    def unescape(value):
        return re.sub(r'\\([0-7]{3})',lambda match:chr(int(match[1],8)),value)
    for line in Path(mountinfo).read_text().splitlines():
        before,after=line.split(' - ',1)
        fields=before.split();mount=Path(unescape(fields[4]));kind=after.split()[0]
        if path==mount or mount in path.parents:
            if best is None or len(mount.parts)>best[0]:best=(len(mount.parts),kind)
    if best is None:raise ValueError('无法确认录音目录所在的文件系统')
    return best[1]

def require_local(path,mountinfo=Path('/proc/self/mountinfo')):
    if filesystem_type(path,mountinfo) not in LOCAL_TYPES:
        raise ValueError('录音目录须位于本地 Linux 文件系统；NFS 请用于单独归档')

def prepare(root=Path('/'),*,account=None,dashboard_gid=None,mountinfo=Path('/proc/self/mountinfo')):
    """Fixed root helper. Never starts radio services or adopts foreign files."""
    root=Path(root)
    if os.geteuid()!=0:raise ValueError('Recording preparation requires root')
    require_system_ready(root)
    import pwd,grp
    user=account or pwd.getpwnam('dmr-recorder')
    if account is None and user.pw_uid==0:raise ValueError('Recorder account must not be root')
    if dashboard_gid is None:dashboard_gid=account.pw_gid if account is not None else grp.getgrnam('dmr-dashboard').gr_gid
    config=load(root)
    # Historical roots are never created, chowned or adopted.
    target=root/config['directory'].lstrip('/')
    require_local(target,mountinfo)
    for parent in [*reversed(target.parents),target]:
        if not os.path.lexists(parent):parent.mkdir(mode=0o755 if parent!=target else 0o700)
        info=parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0,user.pw_uid)
            or (info.st_mode&0o022 and not(info.st_uid==0 and info.st_mode&stat.S_ISVTX))):
            raise ValueError('录音目录存在不安全的父路径')
    children=list(target.iterdir())
    if children:
        marker=target/'.dmr-recordings.json'
        fd=os.open(marker,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as file:
            info=os.fstat(file.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=user.pw_uid or info.st_nlink!=1
                or info.st_mode&0o077 or not 0<info.st_size<=1024):
                raise ValueError('录音目录不是本项目的私有目录')
            marker_value=_json(file.read(1025))
        if (set(marker_value)!={'format','owner'} or marker_value['format']!=1
            or not re.fullmatch(r'[0-9a-f]{32}',str(marker_value['owner']))):
            raise ValueError('录音目录项目标记无效')
    elif target.stat().st_uid not in (0,user.pw_uid):raise ValueError('录音目录归属无效')
    os.chown(target,user.pw_uid,user.pw_gid);os.chmod(target,0o700)
    runtime=root/'run/dmr-recording'
    runtime.mkdir(mode=0o750,parents=True,exist_ok=True)
    info=runtime.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0,user.pw_uid):
        raise ValueError('录音运行目录无效')
    # SGID inheritance lets the recorder create a dashboard-readable socket
    # without membership in the privileged controller's dashboard group.
    os.chown(runtime,user.pw_uid,dashboard_gid);os.chmod(runtime,0o2750)
    return {'prepared':True,'enabled':config['enabled']}


def require_system_ready(root=Path('/')):
    """Read-only non-root startup guard; the root fence survives /run loss."""
    path=Path(root)
    for part in ('var','lib','dmr-recording-maintenance'):
        path=path/part
        try:info=path.lstat()
        except FileNotFoundError:return
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            raise ValueError('录音系统维护标记路径无效')
    marker=path/'system.json'
    try:info=marker.lstat()
    except FileNotFoundError:return
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022:
        raise ValueError('录音系统维护标记无效')
    raise ValueError('系统软件维护尚未完成，录音保持暂停；热点继续运行')
