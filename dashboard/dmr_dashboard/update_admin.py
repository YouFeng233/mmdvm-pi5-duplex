"""Sanitized administrator update status and fixed systemd job submission."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from . import __version__
from . import update_bundle as bundles
from .app_transaction import ApplicationTransaction, _atomic_json, _identifier
from .maintenance import configuration_write

MODULES=('system_updates.py','native_update.py','device_profile.py','maintenance.py','update_bundle.py','app_transaction.py','config_snapshot.py','update_worker.py','__init__.py')
RUNTIME={*('usr/lib/dmr-updater/dmr_dashboard/'+name for name in MODULES),
         'usr/lib/dmr-updater/entry.py','usr/local/sbin/dmr-app-update',
         'usr/lib/dmr-updater/system-entry.py','usr/local/sbin/dmr-system-update'}
VERSION=re.compile(r'[A-Za-z0-9][A-Za-z0-9.+_-]{0,127}')


def runtime_ready(root):
    try:
        meta=bundles._json(bundles._read_regular(bundles._under(root,'usr/lib/dmr-updater/runtime.json'),16384,trusted=True))
        files=meta.get('files_sha256') if isinstance(meta,dict) else None
        if type(meta.get('schema')) is not int or meta['schema']!=1 or meta.get('application_self_update') is not False or not isinstance(files,dict) or set(files)!=RUNTIME:return False
        if any(not (bundles._under(root,'usr/local/sbin/'+name).stat().st_mode&0o100) for name in ('dmr-app-update','dmr-system-update')):return False
        return all(isinstance(digest,str) and re.fullmatch('[0-9a-f]{64}',digest) and
                   hashlib.sha256(bundles._read_regular(bundles._under(root,name),bundles.MAX_FILE,trusted=True)).hexdigest()==digest
                   for name,digest in files.items())
    except (OSError,ValueError,AttributeError):return False


def _unit(name,runner):
    if not (re.fullmatch(r'dmr-(?:app|system)-update@[0-9a-f]{32}\.service',name) or name in ('dmr-app-update-recover.service','dmr-app-fetch.service','dmr-system-plan.service','dmr-system-reboot.service')):raise ValueError('Invalid update unit')
    result=runner(['/usr/bin/systemctl','show',name,'--property=LoadState,ActiveState,Result,Job'],capture_output=True,text=True,timeout=5,check=True)
    if len(result.stdout)>8192:raise ValueError('Invalid service state')
    data=dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    active=data.get('ActiveState')
    if data.get('LoadState')!='loaded' or active not in ('inactive','activating','active','deactivating','failed'):raise ValueError('Update service is unavailable')
    raw=data.get('Job')
    if raw is None:raise ValueError('Missing service job state')
    job=raw.split(' ',1)[0] if raw else '0'
    if not job.isdecimal():raise ValueError('Invalid service job state')
    return {'active':active,'queued':int(job)!=0,'failed':data.get('Result') not in (None,'success')}


def _read_request(root):
    path=bundles._under(root,'var/lib/dmr-updates/request.json')
    if not os.path.lexists(path):return None
    data=bundles._json(bundles._read_regular(path,1024,trusted=True))
    if not isinstance(data,dict) or set(data)!={'schema','staged_id'} or type(data['schema']) is not int or data['schema']!=1:raise ValueError('Invalid update request state')
    return _identifier(data['staged_id'])


def _last(root):
    path=bundles._under(root,'var/lib/dmr-updates/last-result.json')
    if not os.path.lexists(path):return None
    data=bundles._json(bundles._read_regular(path,4096,trusted=True))
    if not isinstance(data,dict) or type(data.get('schema')) is not int or data['schema']!=1 or data.get('ok') is not True:raise ValueError('Invalid maintenance result')
    value={'staged_id':_identifier(data['staged_id'])}
    for name in ('installed','recovered','kept_committed_program','boot_service_policy'):
        if name in data:
            if type(data[name]) is not bool:raise ValueError('Invalid maintenance result')
            value[name]=data[name]
    if (data.get('installed') is True)==(data.get('recovered') is True):raise ValueError('Invalid maintenance result kind')
    version=data.get('version')
    if isinstance(version,str) and VERSION.fullmatch(version):value['version']=version
    return value


def status(root=Path('/'),*,runner=None):
    root=bundles._device_root(root)
    result={'ok':True,'schema':1,'current_version':__version__,'runtime_ready':runtime_ready(root),
            'channel_ready':False,'channel_name':None,'fetch_ready':False,'fetch_state':'unavailable','fetch_result':None,
            'trust_ready':False,'service_ready':False,'state':'idle','phase':'idle','staged':[],'last_result':None}
    try:key,key_id,floor=bundles._load_trust(root);result['trust_ready']=True
    except (OSError,ValueError):key_id=None;floor=None
    base=bundles._under(root,'var/lib/dmr-updates')
    try:
        requested=_read_request(root);result['last_result']=_last(root)
        result['requested_id']=requested
        job=None
        if os.path.lexists(base/'job.json'):
            from types import SimpleNamespace
            from .update_worker import UpdateWorker
            job=UpdateWorker(root,services=SimpleNamespace(quiescent=lambda:False))._read()
            result.update(state='maintaining',phase='preparing',active_id=job['stage_id'])
        if os.path.lexists(base/'pending.json'):
            record=ApplicationTransaction(root,lambda:False)._read_record()
            if job and record['stage_id']!=job['stage_id']:raise ValueError('Maintenance journals differ')
            result.update(state='maintaining' if job else 'recovery_required',phase=record['phase'])
        if result['runtime_ready'] and (root==Path('/') or runner is not None):
            try:
                run=runner or subprocess.run
                unit=_unit('dmr-app-update@'+(requested or '0'*32)+'.service',run)
                recovery=_unit('dmr-app-update-recover.service',run)
                result['service_ready']=True
                if recovery['queued'] or recovery['active'] in ('active','activating','deactivating'):result.update(state='maintaining',phase='recovering')
                elif unit['queued'] or unit['active'] in ('active','activating','deactivating'):
                    if result['state']=='idle':result.update(state='maintaining',phase='queued')
                elif result['state']=='idle' and requested:
                    last=result['last_result']
                    if last and last['staged_id']==requested:result['state']='succeeded' if last.get('installed') else 'recovered'
                    else:result['state']='failed' if unit['failed'] or unit['active']=='failed' else 'not_started'
            except (OSError,ValueError,subprocess.SubprocessError):
                result['service_ready']=False
                if result['state']=='idle':result.update(state='unavailable',phase='unknown')
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        result.update(state='recovery_required',phase='unknown')
    # Display only protected staging metadata. Installation independently verifies
    # the complete original archive again; this list is not an integrity verdict.
    staging=bundles._under(root,'var/lib/dmr-updates/staging')
    if result['trust_ready'] and staging.is_dir():
        import itertools
        for path in itertools.islice(staging.iterdir(),64):
            if path.is_symlink() or not path.is_dir() or not re.fullmatch('[0-9a-f]{32}',path.name):continue
            try:
                content=bundles._read_regular(bundles._under(root,'var/lib/dmr-updates/staging/'+path.name+'/manifest.json'),1024*1024,trusted=True)
                manifest=bundles._manifest(content,key_id,floor)
                entry={'staged_id':path.name,'version':manifest['version'],'sequence':manifest['sequence']}
                if 'dmr_dashboard/native/MMDVM-Host' in manifest['files']:entry['includes_core']=True
                result['staged'].append(entry)
            except (OSError,ValueError):continue
        result['staged'].sort(key=lambda value:value['sequence'],reverse=True)
    try:
        from .update_channel import load_channel
        channel=load_channel(root)
        result.update(channel_ready=True,channel_name=channel['name'])
        if result['runtime_ready'] and (root==Path('/') or runner is not None):
            fetch=_unit('dmr-app-fetch.service',runner or subprocess.run)
            result['fetch_ready']=True
            result['fetch_state']='downloading' if fetch['queued'] or fetch['active'] in ('active','activating','deactivating') else 'failed' if fetch['failed'] or fetch['active']=='failed' else 'idle'
        path=base/'fetch-result.json'
        if os.path.lexists(path):
            data=bundles._json(bundles._read_regular(path,4096,trusted=True))
            if not isinstance(data,dict) or type(data.get('schema')) is not int or data['schema']!=1 or type(data.get('ok')) is not bool:raise ValueError('Invalid download result')
            if data['ok']:
                no_update=data.get('no_update') is True
                expected={'schema','ok','version','sequence','no_update' if no_update else 'staged_id'}
                if set(data)!=expected or not isinstance(data['version'],str) or not VERSION.fullmatch(data['version']) or not bundles._integer(data['sequence']):raise ValueError('Invalid download result')
                result['fetch_result']={'ok':True,'version':data['version'],'sequence':data['sequence']}
                if no_update:result['fetch_result']['no_update']=True
                else:result['fetch_result']['staged_id']=_identifier(data['staged_id'])
            elif set(data)=={'schema','ok'}:result['fetch_result']={'ok':False}
            else:raise ValueError('Invalid download result')
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        result['fetch_ready']=False
    result['can_install']=result['runtime_ready'] and result['trust_ready'] and result['service_ready'] and result['state'] not in ('maintaining','recovery_required') and result['fetch_state']!='downloading'
    from .device_profile import inventory,compatible,DEFAULT_TARGETS
    from .update_upload import active
    from . import system_updates
    result['device']=inventory(root)
    result['system_maintenance']=system_updates.public_status(root)
    result['system_service_ready']=False;result['system_task_active']=False
    if result['runtime_ready'] and (root==Path('/') or runner is not None):
        try:
            system_job=result['system_maintenance'].get('job') or {}
            for name in ('dmr-system-plan.service','dmr-system-update@'+system_job.get('plan_id','0'*32)+'.service','dmr-system-reboot.service'):
                unit=_unit(name,runner or subprocess.run)
                result['system_task_active'] |= unit['queued'] or unit['active'] in ('active','activating','deactivating')
            result['system_service_ready']=True
            if not result['system_task_active'] and system_job.get('phase') in ('planning','downloading','installing'):
                result['system_maintenance']['job']['phase']='needs_attention' if system_job['phase']=='installing' else 'failed'
        except (OSError,ValueError,subprocess.SubprocessError):pass
    try:result['upload_active']=active(root)
    except (OSError,ValueError):result['upload_active']=True
    targets=DEFAULT_TARGETS
    try:
        profile_path=bundles._under(root,'opt/dmr-dashboard/dmr_dashboard/software.json')
        if profile_path.exists():
            from .device_profile import validate_profile
            profile=validate_profile(bundles._json(bundles._read_regular(profile_path,16384,trusted=True)),__version__)
            targets=profile['targets']
    except (OSError,ValueError):targets=[]
    result['hardware_supported']=compatible({'targets':targets},result['device'])
    result['maintenance_ready']=result['can_install'] and result['hardware_supported']
    result['can_stage']=result['maintenance_ready'] and not system_updates.busy_or_dirty(root) and not result['system_task_active']
    result['can_install']=result['can_stage'] and not result['upload_active']
    result['can_upload']=result['can_install'];result['upload_limit_bytes']=bundles.MAX_ARCHIVE
    result['can_fetch']=result['can_install'] and result['channel_ready'] and result['fetch_ready']
    return result


def queue_install(root,data,*,runner=None):
    """Serialize submission even outside the controller; never accept shell input."""
    if not isinstance(data,dict) or set(data) not in ({'staged_id'},{'staged_id','confirm_radio'}):raise ValueError('更新请求字段无效')
    try:staged_id=_identifier(data['staged_id'])
    except ValueError:raise ValueError('更新包标识无效') from None
    if 'confirm_radio' in data and type(data['confirm_radio']) is not bool:raise ValueError('收发维护确认无效')
    root=bundles._device_root(root)
    if root!=Path('/') and runner is None:raise ValueError('Fixture roots require a simulated service runner')
    with configuration_write(root):
        return _queue_locked(root,staged_id,runner,data.get('confirm_radio',False))


def _queue_locked(root,staged_id,runner,confirm_radio=False):
    info=status(root,runner=runner)
    if not info['can_install']:raise ValueError('更新组件尚未就绪，或有任务需要恢复')
    release=ApplicationTransaction(root,lambda:False)._verified_stage(staged_id)
    if (release.profile or {}).get('components') and not confirm_radio:raise ValueError('此升级包含DMR核心，请先确认短暂停止收发')
    base=bundles._under(root,'var/lib/dmr-updates');request=base/'request.json'
    _atomic_json(request,{'schema':1,'staged_id':staged_id})
    try:
        (runner or subprocess.run)(['/usr/bin/systemctl','start','--no-block','dmr-app-update@'+staged_id+'.service'],check=True,capture_output=True,text=True,timeout=5)
    except (OSError,subprocess.SubprocessError):
        # An enqueue timeout can happen after systemd accepted the job. Keep
        # its identity for status polling; never claim that nothing was installed.
        raise ValueError('未能确认更新任务状态，请刷新状态后再试') from None
    return {'ok':True,'accepted':True,'staged_id':staged_id}


def queue_fetch(root,data,*,runner=None):
    if not isinstance(data,dict) or data:raise ValueError('更新请求字段无效')
    root=bundles._device_root(root)
    if root!=Path('/') and runner is None:raise ValueError('Fixture roots require a simulated service runner')
    with configuration_write(root):
        if not status(root,runner=runner)['can_fetch']:raise ValueError('下载组件尚未就绪，或有任务正在运行')
        try:
            (runner or subprocess.run)(['/usr/bin/systemctl','start','--no-block','dmr-app-fetch.service'],check=True,capture_output=True,text=True,timeout=5)
        except (OSError,subprocess.SubprocessError):
            raise ValueError('未能确认下载任务状态，请刷新状态后再试') from None
    return {'ok':True,'accepted':True}


def queue_system(root,action,data,*,runner=None):
    if not isinstance(data,dict) or set(data)!=({'plan_id'} if action=='install' else set()):raise ValueError('系统维护请求字段无效')
    root=bundles._device_root(root)
    if root!=Path('/') and runner is None:raise ValueError('Fixture roots require a simulated service runner')
    with configuration_write(root):
        info=status(root,runner=runner);system=info['system_maintenance'];job=system.get('job') or {}
        if (not info['maintenance_ready'] or not info['system_service_ready'] or not system['supported'] or info['system_task_active'] or info['upload_active']):raise ValueError('系统维护组件尚未就绪，或已有任务')
        if action=='plan':
            if job.get('phase') in ('downloading','installing','needs_attention'):raise ValueError('请先处理未完成的系统维护')
            unit='dmr-system-plan.service'
        elif action=='install':
            from .system_updates import _load_plan
            identifier=_identifier(data['plan_id']);plan=_load_plan(root,identifier)
            if job.get('plan_id')!=identifier or job.get('phase') not in ('planned','needs_attention','installing'):raise ValueError('维护计划未就绪，请重新检查')
            unit='dmr-system-update@'+identifier+'.service'
        elif action=='reboot':
            if job.get('phase')!='succeeded' or job.get('reboot_required') is not True:raise ValueError('当前没有需要重启的系统维护')
            unit='dmr-system-reboot.service'
        else:raise ValueError('系统维护操作无效')
        try:(runner or subprocess.run)(['/usr/bin/systemctl','start','--no-block',unit],check=True,capture_output=True,text=True,timeout=5)
        except (OSError,subprocess.SubprocessError):raise ValueError('未能确认维护任务状态，请刷新后查看') from None
    return {'ok':True,'accepted':True}
