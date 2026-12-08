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

MODULES=('maintenance.py','update_bundle.py','app_transaction.py','config_snapshot.py','update_worker.py','__init__.py')
RUNTIME={*('usr/lib/dmr-updater/dmr_dashboard/'+name for name in MODULES),
         'usr/lib/dmr-updater/entry.py','usr/local/sbin/dmr-app-update'}
VERSION=re.compile(r'[A-Za-z0-9][A-Za-z0-9.+_-]{0,127}')


def runtime_ready(root):
    try:
        meta=bundles._json(bundles._read_regular(bundles._under(root,'usr/lib/dmr-updater/runtime.json'),16384,trusted=True))
        files=meta.get('files_sha256') if isinstance(meta,dict) else None
        if type(meta.get('schema')) is not int or meta['schema']!=1 or meta.get('application_self_update') is not False or not isinstance(files,dict) or set(files)!=RUNTIME:return False
        if not (bundles._under(root,'usr/local/sbin/dmr-app-update').stat().st_mode&0o100):return False
        return all(isinstance(digest,str) and re.fullmatch('[0-9a-f]{64}',digest) and
                   hashlib.sha256(bundles._read_regular(bundles._under(root,name),bundles.MAX_FILE,trusted=True)).hexdigest()==digest
                   for name,digest in files.items())
    except (OSError,ValueError,AttributeError):return False


def _unit(name,runner):
    if not (re.fullmatch(r'dmr-app-update@[0-9a-f]{32}\.service',name) or name=='dmr-app-update-recover.service'):raise ValueError('Invalid update unit')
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
                result['staged'].append({'staged_id':path.name,'version':manifest['version'],'sequence':manifest['sequence']})
            except (OSError,ValueError):continue
        result['staged'].sort(key=lambda value:value['sequence'],reverse=True)
    result['can_install']=result['runtime_ready'] and result['trust_ready'] and result['service_ready'] and result['state'] not in ('maintaining','recovery_required')
    return result


def queue_install(root,data,*,runner=None):
    """Serialize submission even outside the controller; never accept shell input."""
    if not isinstance(data,dict) or set(data)!={'staged_id'}:raise ValueError('更新请求字段无效')
    try:staged_id=_identifier(data['staged_id'])
    except ValueError:raise ValueError('更新包标识无效') from None
    root=bundles._device_root(root)
    if root!=Path('/') and runner is None:raise ValueError('Fixture roots require a simulated service runner')
    with configuration_write(root):
        return _queue_locked(root,staged_id,runner)


def _queue_locked(root,staged_id,runner):
    info=status(root,runner=runner)
    if not info['can_install']:raise ValueError('更新组件尚未就绪，或有任务需要恢复')
    ApplicationTransaction(root,lambda:False)._verified_stage(staged_id)
    base=bundles._under(root,'var/lib/dmr-updates');request=base/'request.json'
    _atomic_json(request,{'schema':1,'staged_id':staged_id})
    try:
        (runner or subprocess.run)(['/usr/bin/systemctl','start','--no-block','dmr-app-update@'+staged_id+'.service'],check=True,capture_output=True,text=True,timeout=5)
    except (OSError,subprocess.SubprocessError):
        # An enqueue timeout can happen after systemd accepted the job. Keep
        # its identity for status polling; never claim that nothing was installed.
        raise ValueError('未能确认更新任务状态，请刷新状态后再试') from None
    return {'ok':True,'accepted':True,'staged_id':staged_id}
