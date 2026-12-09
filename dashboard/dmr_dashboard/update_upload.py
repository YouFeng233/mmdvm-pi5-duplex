"""Bounded authenticated chunk upload into root-owned staging; never installs."""
import base64
import binascii
import json
import os
from pathlib import Path
import shutil
import stat
import time
import uuid
from . import update_bundle as bundles
from .app_transaction import _atomic_json, _identifier
from .maintenance import configuration_write

CHUNK=4096
LIFETIME=30*60


def _paths(root):
    base=bundles._under(root,'var/lib/dmr-updates/uploads')
    return base,base/'active.json',base/'incoming.zip'


def active(root):
    base,meta,part=_paths(root)
    if not os.path.lexists(meta):return False
    value=_load(root)
    return time.time()<value['expires_at']


def _load(root):
    base,meta,part=_paths(root)
    value=bundles._json(bundles._read_regular(meta,2048,trusted=True,secret=True))
    if (not isinstance(value,dict) or set(value)!={'schema','upload_id','bytes','expires_at'} or type(value['schema']) is not int or value['schema']!=1
        or type(value['bytes']) is not int or not 1<=value['bytes']<=bundles.MAX_ARCHIVE
        or type(value['expires_at']) is not int):raise ValueError('上传状态无效，请检查本机维护状态')
    _identifier(value['upload_id']);return value


def _clear(root):
    base,meta,part=_paths(root)
    for p in (meta,part):
        # Do not follow links even when clearing an expired upload.
        if p.is_symlink():raise ValueError('上传存储路径无效')
        p.unlink(missing_ok=True)
    bundles._sync_directory(base)


def handle(root,action,data,*,runner=None):
    root=bundles._device_root(root)
    if not isinstance(data,dict):raise ValueError('上传请求字段无效')
    from .update_admin import status
    with configuration_write(root):
        base,meta,part=_paths(root)
        if action=='begin':
            if set(data)!={'bytes'} or type(data['bytes']) is not int or not 1<=data['bytes']<=bundles.MAX_ARCHIVE:raise ValueError('升级文件大小无效，最大64MiB')
            info=status(root,runner=runner)
            if not info.get('can_stage'):raise ValueError('维护组件尚未就绪，或已有更新任务')
            base.mkdir(parents=True,exist_ok=True,mode=0o700)
            if stat.S_IMODE(base.stat().st_mode)!=0o700:raise ValueError('上传目录必须为私有目录')
            if active(root):raise ValueError('已有上传任务，请先取消或等待过期')
            if shutil.disk_usage(base).free<data['bytes']*4+64*1024*1024:raise ValueError('升级暂存空间不足')
            _clear(root)
            value={'schema':1,'upload_id':uuid.uuid4().hex,'bytes':data['bytes'],'expires_at':int(time.time())+LIFETIME}
            fd=os.open(part,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
            _atomic_json(meta,value)
            return {'ok':True,'upload_id':value['upload_id'],'chunk_bytes':CHUNK}
        expected={'upload_id','offset','data'} if action=='chunk' else {'upload_id'}
        if set(data)!=expected:raise ValueError('上传请求字段无效')
        value=_load(root)
        if data['upload_id']!=value['upload_id'] or not active(root):raise ValueError('上传任务不存在或已过期')
        if action=='cancel':_clear(root);return {'ok':True,'cancelled':True}
        if action=='chunk':
            if type(data['offset']) is not int or not isinstance(data['data'],str) or not 1<=len(data['data'])<=((CHUNK+2)//3)*4:raise ValueError('上传数据大小无效')
            try:block=base64.b64decode(data['data'],validate=True)
            except (ValueError,binascii.Error):raise ValueError('上传数据编码无效') from None
            if not 1<=len(block)<=CHUNK:raise ValueError('上传数据大小无效')
            fd=os.open(part,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK)
            try:
                info=os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600:raise ValueError('上传存储路径无效')
                if data['offset']!=info.st_size or info.st_size+len(block)>value['bytes']:raise ValueError('上传偏移或文件长度无效')
                with os.fdopen(fd,'ab',closefd=False) as stream:stream.write(block);stream.flush()
                return {'ok':True,'received_bytes':info.st_size+len(block)}
            finally:os.close(fd)
        if action!='finish':raise ValueError('上传操作无效')
        if not status(root,runner=runner).get('can_stage'):raise ValueError('维护组件尚未就绪，或已有更新任务')
        try:
            content=bundles._read_regular(part,bundles.MAX_ARCHIVE,trusted=True,secret=True)
            if len(content)!=value['bytes']:raise ValueError('上传未完成，请重新选择文件')
            result=bundles.stage_bundle(part,root)
            return {**result,'uploaded':True}
        finally:_clear(root)
