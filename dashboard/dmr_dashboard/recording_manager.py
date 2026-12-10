# SPDX-License-Identifier: GPL-2.0-or-later
"""Root-only fixed recording configuration transaction; never touches radio."""
import copy
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import time
import uuid
from .recording_config import DEFAULTS,EDITABLE,load,validate,require_local,require_system_ready
from .recording_component import installed,effective
from .maintenance import configuration_write,configuration_lock
from .recording_service import configuration_digest
from .update_bundle import _json

class Manager:
    def __init__(self,root=Path('/'),*,runner=None,probe=None,account=None,dry_run=False):
        self.root=Path(root);self.dry_run=dry_run
        if self.root!=Path('/') and not dry_run and (runner is None or probe is None or account is None):
            raise ValueError('Fixture roots require simulated services, probe and account')
        self.runner=runner or subprocess.run;self.probe=probe;self.account=account
        self.path=self.root/'etc/mmdvm-dmr/recording.json'
    def run(self,*arguments,timeout=10):
        try:return self.runner(['/usr/bin/systemctl',*arguments],capture_output=True,text=True,timeout=timeout,check=True)
        except subprocess.TimeoutExpired:raise TimeoutError('录音服务操作仍在等待，请查看当前状态') from None
        except subprocess.CalledProcessError:raise OSError('录音服务操作失败，请检查当前状态') from None
    def telemetry(self):
        if self.probe is not None:return self.probe()
        from .recording_rpc import request
        return request('status',socket_path=self.root/'run/dmr-recording/service.sock')
    def unit_state(self,name='dmr-recording.service'):
        result=self.run('show',name,'--property=ActiveState')
        return dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line).get('ActiveState','unknown')
    def status(self):
        config=load(self.root)
        result={'ok':True,'installed':False,'configuration':{k:v for k,v in config.items() if k!='previous'},
                'previous_directories':[item['directory'] for item in config['previous'] if item['directory']!=config['directory']],
                'ready':False,'starting':False,'can_apply':False,'warning':'录音组件尚未安装'}
        if self.dry_run or not installed(self.root):return result
        try:
            if not effective(self.root,self.runner):
                result['warning']='录音单元未就绪，请完成组件安装';return result
        except (OSError,subprocess.SubprocessError):return result
        result['installed']=True
        try:
            live=self.telemetry()
            result.update(ready=live.get('ready') is True and live.get('configuration_digest')==configuration_digest(config),
                          starting=live.get('configuration_digest')==configuration_digest(config) and live.get('ready') is not True,
                          warning=live.get('warning',''),capture_ready=live.get('capture_ready') is True,
                          active_writers=live.get('active_writers'),queued_frames=live.get('queued_frames'),
                          busy_io=live.get('busy_io'),pending_archive=live.get('pending_archive'),
                          archive_worker=live.get('archive_worker') if isinstance(live.get('archive_worker'),dict) else None)
            result['can_apply']=(result['ready'] and type(live.get('active_writers')) is int and live['active_writers']==0
                                 and type(live.get('queued_frames')) is int and live['queued_frames']==0 and live.get('busy_io') is False)
        except (OSError,ValueError,KeyError):
            result['can_apply']=self.unit_state() in ('inactive','failed')
            result.update(starting=self.unit_state() in ('active','activating') or self.unit_state('dmr-recording-prepare.service') in ('active','activating'),warning='录音服务尚未就绪，电台继续收发')
        return result
    def _write(self,config):
        user=self.account or pwd.getpwnam('dmr-recorder')
        temporary=self.path.with_name('.recording-'+uuid.uuid4().hex)
        try:
            with temporary.open('xb') as file:
                file.write(json.dumps(config,ensure_ascii=False,allow_nan=False,sort_keys=True).encode())
                os.fchown(file.fileno(),0,user.pw_gid);os.fchmod(file.fileno(),0o640)
                file.flush();os.fsync(file.fileno())
            os.replace(temporary,self.path)
            fd=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:temporary.unlink(missing_ok=True)
    def _target_known(self,config,old,live):
        path=self.root/config['directory'].lstrip('/')
        require_local(path)
        if not path.exists() or not list(path.iterdir()):return
        expected=next((item['owner'] for item in old['previous'] if item['directory']==config['directory']),None)
        if config['directory']==old['directory'] and live:expected=live.get('primary_owner') or expected
        if not expected and config['directory']!=old['directory']:raise ValueError('目标目录已有资料且未登记；不会接管或移动其中的文件')
        marker=path/'.dmr-recordings.json'
        fd=os.open(marker,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as file:
            info=os.fstat(file.fileno())
            user=self.account or pwd.getpwnam('dmr-recorder')
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=user.pw_uid or info.st_nlink!=1 or info.st_size>1024:
                raise ValueError('目标录音目录归属无效')
            value=_json(file.read(1025))
        import re
        if not re.fullmatch(r'[0-9a-f]{32}',str(value.get('owner'))) or (expected and value['owner']!=expected):raise ValueError('目标录音目录标识已改变')
    def apply(self,patch):
        if self.dry_run:raise ValueError('模拟控制器不启动录音')
        if not installed(self.root) or not effective(self.root,self.runner):raise ValueError('请先完成录音组件安装')
        patch=validate(patch,partial=True)
        with configuration_write(self.root):
            require_system_ready(self.root)
            old=load(self.root);config=validate({**old,**patch})
            try:live=self.telemetry()
            except (OSError,ValueError,KeyError):live=None
            failure=None;prepare_pending=False
            with configuration_lock(self.root/'run/lock/dmr-recording-writes.lock',timeout=.2):
                state=self.unit_state()
                if live:
                    if (type(live.get('active_writers')) is not int or live['active_writers']!=0
                        or type(live.get('queued_frames')) is not int or live['queued_frames']!=0
                        or live.get('busy_io') is not False):
                        raise ValueError('录音或维护正在进行，请等待当前段落完成')
                elif state not in ('inactive','failed'):
                    raise ValueError('录音服务状态未知，请稍后重试')
                if config['directory']!=old['directory'] and live:
                    owner=live.get('primary_owner')
                    if not isinstance(owner,str) or len(owner)!=32:raise ValueError('无法确认旧录音目录')
                    if not any(item['directory']==old['directory'] for item in config['previous']):
                        config['previous'].append({'directory':old['directory'],'owner':owner})
                    config=validate(config)
                self._target_known(config,old,live)
                self.run('stop','dmr-recording.service',timeout=25)
                if self.unit_state() not in ('inactive','failed'):raise ValueError('录音服务未停止，配置未更改')
                try:
                    self._write(config)
                    self.run('start','dmr-recording-prepare.service',timeout=15)
                except TimeoutError:
                    # The systemd job is still authoritative. Its fixed
                    # ExecStartPost starts the recorder when preparation ends.
                    prepare_pending=True
                except (OSError,ValueError) as error:
                    self._write(old);failure=error
            # Release EX before startup recovery takes SH. The global
            # configuration maintenance lock still prevents a reboot/update.
            if failure is not None:
                self.run('start','dmr-recording.service',timeout=10)
                raise failure
            if prepare_pending:
                return {'ok':True,'starting':True,'ready':False,'radio_restarted':False}
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                try:
                    status=self.telemetry()
                    if status.get('configuration_digest')==configuration_digest(config) and status.get('ready') is True:
                        owner=status.get('primary_owner')
                        if isinstance(owner,str) and len(owner)==32 and not any(item['directory']==config['directory'] for item in config['previous']):
                            config['previous'].append({'directory':config['directory'],'owner':owner})
                            self._write(validate(config))
                        return {'ok':True,'starting':False,'ready':True,'radio_restarted':False}
                except (OSError,ValueError,KeyError):pass
                time.sleep(.1)
            # A live process may still be recovering. An observation timeout
            # is not a failed start and must not cause a duplicate restart.
            return {'ok':True,'starting':True,'ready':False,'radio_restarted':False}
