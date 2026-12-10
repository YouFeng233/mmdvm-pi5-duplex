"""Administrator-confirmed reboot using the existing fixed systemd unit."""
from contextlib import contextmanager,ExitStack
import argparse
import hashlib
import hmac
import http.client
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
import uuid
from . import update_bundle as bundles
from .app_transaction import _atomic_json
from .maintenance import configuration_write, configuration_lock, MaintenanceBusy

UNIT='dmr-system-reboot.service'
EXPECTED_UNIT=b"""[Unit]
Description=Administrator confirmed DMR appliance reboot
After=dmr-dashboard.service dmr-control.service

[Service]
Type=oneshot
Environment=PYTHONPATH=/opt/dmr-dashboard
ExecStart=/usr/bin/python3 -B -m dmr_dashboard.power execute
TimeoutStartSec=20
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/dmr-updates /run/lock
"""
TOKEN=re.compile(r'[A-Za-z0-9_-]{43}')
IDLE_SECONDS=5
BASE_SERVICES=('dmr-dashboard.service','dmr-control.service','mmdvm-dmr-host.service','mmdvm-dmr-gateway.service')


def telemetry():
    c=http.client.HTTPConnection('127.0.0.1',8080,timeout=2)
    try:
        c.request('GET','/api/state');r=c.getresponse();raw=r.read(65537)
        if r.status!=200 or len(raw)>65536:raise ValueError('无法确认电台状态，请稍后重试')
        return bundles._json(raw)
    finally:c.close()


def agent_health():
    c=http.client.HTTPConnection('127.0.0.1',19999,timeout=2)
    try:
        c.request('GET','/api/v1/info');r=c.getresponse();raw=r.read(65537)
        return r.status==200 and len(raw)<=65536 and isinstance(bundles._json(raw),dict)
    except (OSError,ValueError,http.client.HTTPException):return False
    finally:c.close()


@contextmanager
def recording_write_guard(root):
    # Recording and archive writers must take a shared flock on this same file;
    # a reboot takes the exclusive lock until its shutdown request is accepted.
    # The recorder integration must implement this contract before enabling it.
    with configuration_lock(Path(root)/'run/lock/dmr-recording-writes.lock',timeout=.1):
        yield


@contextmanager
def execution_guard(root,timeout=5):
    """Retry checked lock entry contention before submitting any command.

    A queued worker can start before the submitting controller releases locks.
    Retry entry contention only, never admission or a submitted reboot.
    """
    deadline=time.monotonic()+timeout
    while True:
        stack=ExitStack()
        try:
            stack.enter_context(configuration_write(root))
            stack.enter_context(recording_write_guard(root))
        except MaintenanceBusy:
            stack.close()
            if time.monotonic()>=deadline:raise
            time.sleep(.1)
            continue
        except BaseException:
            stack.close();raise
        try:yield
        finally:stack.close()
        return

class ReceiptError(ValueError):
    """Only a proved invalid/expired bearer receipt may invalidate the UI token."""


class Power:
    def __init__(self,root=Path('/'),*,runner=None,probe=None,clock=None,uptime=None,monitor_probe=None):
        self.root=bundles._device_root(root)
        if self.root!=Path('/') and (runner is None or probe is None):raise ValueError('Fixture roots require simulated services and telemetry')
        if self.root==Path('/') and os.geteuid()!=0:raise ValueError('管理员控制服务未就绪')
        self.runner=runner or subprocess.run;self.probe=probe or telemetry
        self.monitor_probe=monitor_probe or (agent_health if self.root==Path('/') else lambda:False)
        self.clock=clock or time.time;self.uptime=uptime or time.monotonic
        self.path=bundles._under(self.root,'var/lib/dmr-updates/power-request.json')

    def run(self,args):
        return self.runner(['/usr/bin/systemctl',*args],capture_output=True,text=True,timeout=5)

    def boot(self):
        from .system_updates import _boot_id
        value=_boot_id(self.root)
        if value is None:raise ValueError('无法确认当前启动标识')
        return value

    def ready(self):
        try:
            path=bundles._under(self.root,'etc/systemd/system/'+UNIT)
            if bundles._read_regular(path,16384,trusted=True)!=EXPECTED_UNIT:return False
            result=self.run(['show',UNIT,'--property=LoadState,ExecStart'])
            return (result.returncode==0 and 'LoadState=loaded' in result.stdout and
                    result.stdout.count('argv[]=')==1 and
                    'argv[]=/usr/bin/python3 -B -m dmr_dashboard.power execute ;' in result.stdout)
        except (OSError,ValueError,subprocess.SubprocessError):return False

    def record(self):
        if not self.path.exists():return None
        value=bundles._json(bundles._read_regular(self.path,8192,trusted=True,secret=True))
        fields={'schema','id','phase','boot_id','created','expires_uptime','confirmation_digest','receipt_digest','expected_services'}
        if (not isinstance(value,dict) or set(value)!=fields or type(value['schema']) is not int or value['schema']!=1 or
            not re.fullmatch('[0-9a-f]{32}',str(value['id'])) or value['phase'] not in ('prepared','queued','rebooting','failed') or
            not re.fullmatch('[0-9a-f-]{36}',str(value['boot_id'])) or
            any(type(value[k]) not in (int,float) or not 0<=value[k]<1e12 for k in ('created','expires_uptime')) or
            any(not re.fullmatch('[0-9a-f]{64}',str(value[k])) for k in ('confirmation_digest','receipt_digest')) or
            not isinstance(value['expected_services'],list) or not set(BASE_SERVICES)<=set(value['expected_services']) or
            len(value['expected_services'])!=len(set(value['expected_services'])) or
            any(x not in (*BASE_SERVICES,'dmr-oled.service','netdata.service','dmr-recording.service') for x in value['expected_services'])):
            raise ValueError('重启任务状态需要检查')
        return value

    def maintenance_idle(self,own_unit=False):
        from .update_admin import status,_unit
        info=status(self.root,runner=self.runner)
        job=info.get('system_maintenance',{}).get('job') or {}
        if (not info['runtime_ready'] or not info['service_ready'] or not info['system_service_ready'] or
            info['state'] in ('maintaining','recovery_required','unavailable') or
            info['fetch_state']=='downloading' or info.get('upload_active') or
            job.get('phase') in ('planning','downloading','installing','needs_attention')):
            raise ValueError('正在更新或维护状态未确认，请等待')
        if not own_unit and info['system_task_active']:raise ValueError('系统维护正在运行，请等待')
        if own_unit:
            job=info.get('system_maintenance',{}).get('job') or {}
            for name in ('dmr-system-plan.service','dmr-system-update@'+job.get('plan_id','0'*32)+'.service'):
                unit=_unit(name,self.runner)
                if unit['queued'] or unit['active'] in ('active','activating','deactivating'):
                    raise ValueError('系统维护正在运行，请等待')

    def journal_idle(self):
        # MQTT can miss a call-start when the dashboard restarts mid-PTT. Read
        # the current Host invocation's latest start/end for each slot/direction
        # as independent evidence. Missing/truncated journal evidence is unknown.
        import configparser
        config=configparser.ConfigParser(interpolation=None)
        host=self.root/'etc/mmdvm-dmr/Host.ini'
        raw=bundles._read_regular(host,131072,trusted=True)
        if host.stat().st_mode & 0o007:raise ValueError('电台配置权限需要检查')
        config.read_string(raw.decode())
        if config.getint('Log','DisplayLevel',fallback=0) not in (1,2):raise ValueError('电台日志不足以确认空闲')
        args=['show','mmdvm-dmr-host.service','--property=ActiveState,InvocationID']
        before=self.run(args)
        values=dict(x.split('=',1) for x in before.stdout.splitlines() if '=' in x)
        invocation=values.get('InvocationID','')
        if before.returncode or values.get('ActiveState')!='active' or not re.fullmatch('[0-9a-f]{32}',invocation):
            raise ValueError('无法确认当前电台运行实例')
        for slot in (1,2):
            for direction in ('RF','network'):
                start=rf'DMR Slot {slot}, received {direction} (?:voice header|late entry|data header)'
                end=(rf'DMR Slot {slot}, (?:received {direction} end of voice transmission|ended {direction} data transmission|'
                     rf'{direction} (?:voice transmission lost|data transmission lost|user has timed out)'+
                     (r'|network watchdog has expired' if direction=='network' else '')+r')')
                result=self.runner(['journalctl','_SYSTEMD_INVOCATION_ID='+invocation,'--no-pager','--reverse','-n','1','-o','json',
                                    '--output-fields=MESSAGE,__MONOTONIC_TIMESTAMP','--grep=Starting protocol handlers|'+start+'|'+end],
                                   capture_output=True,text=True,timeout=2)
                if result.returncode or len(result.stdout)>16384:raise ValueError('电台日志证据不足，请等待')
                try:
                    item=bundles._json(result.stdout);message=item['MESSAGE']
                    match=re.fullmatch(r'[DIMWEF]: \d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} (.*)',message)
                    if not match:raise ValueError()
                    message=match[1];age=self.uptime()-int(item['__MONOTONIC_TIMESTAMP'])/1e6
                except (ValueError,KeyError,TypeError):raise ValueError('无法解析电台空闲证据') from None
                if message!='Starting protocol handlers' and re.match(end,message) is None:
                    raise ValueError('电台仍在通话或传输，请等待')
                if not IDLE_SECONDS<=age<1e12:raise ValueError('等待电台连续空闲5秒后重试')
        after=self.run(args)
        if after.returncode or after.stdout!=before.stdout:raise ValueError('电台运行实例已变化，请重试')

    def admission(self,own_unit=False):
        self.maintenance_idle(own_unit)
        value=self.probe();now=self.clock()
        if (not isinstance(value,dict) or value.get('demo') is not False or value.get('broker') is not True or
            type(value.get('now')) not in (int,float) or not -3<=now-value['now']<=3 or
            value.get('services')!={'host':'active','gateway':'active'} or value.get('modem',{}).get('open') is not True):
            if own_unit:
                detail={'reply_type':type(value).__name__}
                if isinstance(value,dict):
                    stamp=value.get('now')
                    detail.update(demo=value.get('demo'),broker=value.get('broker'),
                                  age=now-stamp if type(stamp) in (int,float) else None,
                                  services=value.get('services'),modem_open=value.get('modem',{}).get('open'))
                logging.error('Reboot preflight radio checks=%s',json.dumps(detail,ensure_ascii=False))
            raise ValueError('无法确认电台空闲，请等待连接恢复')
        slots=value.get('slots')
        if not isinstance(slots,dict) or set(slots)!={'1','2'}:raise ValueError('无法确认双时隙状态')
        if any(call is not None and (not isinstance(call,dict) or call.get('status') not in ('end','lost','timeout','interrupted')) for call in slots.values()):
            raise ValueError('正在通话或结束状态未知，请等待')
        self.journal_idle()
        # If a recorder is configured, its implementation must hold the shared
        # recording lock for all unfinished WAV and archive writes.
        config=self.root/'etc/mmdvm-dmr/recording.json'
        if config.exists():
            try:from .recording import power_ready
            except ImportError:raise ValueError('录音组件状态未确认，请等待') from None
            if power_ready(self.root) is not True:raise ValueError('录音组件状态未确认，请等待')

    def status(self):
        ready=self.ready();reason='';eligible=False
        if ready:
            try:
                with configuration_write(self.root),recording_write_guard(self.root):self.admission()
                eligible=True
            except (OSError,ValueError,subprocess.SubprocessError) as error:reason=str(error)
        else:reason='带空闲检查的电源组件尚未安装'
        return {'ok':True,'available':ready,'can_prepare':eligible,'reason':reason,'idle_required_seconds':IDLE_SECONDS}

    def prepare(self):
        with configuration_write(self.root),recording_write_guard(self.root):
            if not self.ready():raise ValueError('带空闲检查的电源组件尚未安装')
            record=self.record()
            if record and record['boot_id']==self.boot() and record['phase'] in ('queued','rebooting') and self.uptime()<record['expires_uptime']:
                raise ValueError('重启请求已提交，请等待')
            self.admission()
            confirmation=secrets.token_urlsafe(32);receipt=secrets.token_urlsafe(32)
            expected=list(BASE_SERVICES)
            if (self.root/'etc/mmdvm-dmr/recording.json').exists():expected.append('dmr-recording.service')
            for unit in ('dmr-oled.service','netdata.service'):
                result=self.run(['is-enabled',unit])
                if result.returncode==0 and result.stdout.strip() in ('enabled','enabled-runtime'):expected.append(unit)
            record={'schema':1,'id':uuid.uuid4().hex,'phase':'prepared','boot_id':self.boot(),
                    'created':self.clock(),'expires_uptime':self.uptime()+60,
                    'confirmation_digest':hashlib.sha256(confirmation.encode()).hexdigest(),
                    'receipt_digest':hashlib.sha256(receipt.encode()).hexdigest(),'expected_services':expected}
            _atomic_json(self.path,record)
            return {'ok':True,'confirmation':confirmation,'receipt':receipt,'expires_in':60}

    def queue(self,confirmation):
        if not isinstance(confirmation,str) or not TOKEN.fullmatch(confirmation):raise ValueError('请重新确认重启')
        with configuration_write(self.root),recording_write_guard(self.root):
            if not self.ready():raise ValueError('带空闲检查的电源组件尚未安装')
            record=self.record()
            if (not record or record['phase']!='prepared' or record['boot_id']!=self.boot() or
                self.uptime()>=record['expires_uptime'] or
                not hmac.compare_digest(record['confirmation_digest'],hashlib.sha256(confirmation.encode()).hexdigest())):
                raise ValueError('重启确认已过期，请重新操作')
            self.admission();record['phase']='queued';_atomic_json(self.path,record)
            try:
                result=self.run(['start','--no-block',UNIT])
                if result.returncode:raise ValueError('重启任务未能提交')
            except (OSError,ValueError,subprocess.SubprocessError):
                # The worker cannot pass the held lock before we revoke a
                # submission whose outcome could not be confirmed.
                record['phase']='failed';_atomic_json(self.path,record)
                raise ValueError('重启任务未能确认，已撤销请求') from None
            return {'ok':True,'accepted':True}

    def execute(self):
        with execution_guard(self.root):
            record=self.record()
            if not record or record['phase']!='queued' or record['boot_id']!=self.boot() or self.uptime()>=record['expires_uptime']:
                raise ValueError('没有有效的管理员重启确认')
            try:
                self.admission(own_unit=True)
                record['phase']='rebooting';_atomic_json(self.path,record)
                try:result=self.run(['reboot','--no-block'])
                except subprocess.TimeoutExpired:
                    # The shutdown request might already be accepted. Keep
                    # awaiting a changed boot ID; never report success yet.
                    return {'ok':True,'reboot_requested':None,'confirmation_pending':True}
                if result.returncode:raise ValueError('系统未接受重启请求')
            except (OSError,ValueError,subprocess.SubprocessError):
                record['phase']='failed';_atomic_json(self.path,record);raise
            return {'ok':True,'reboot_requested':True}

    def _restored_units(self,units):
        # One bounded query avoids serial per-unit waits during boot.
        unknown={name:False for name in units}
        try:
            result=self.runner(['/usr/bin/systemctl','show',*units,'--property=Id,ActiveState'],
                               capture_output=True,text=True,timeout=3)
            if result.returncode or len(result.stdout)>16384:return unknown
            states={}
            for block in result.stdout.strip().split('\n\n'):
                fields={}
                for line in block.splitlines():
                    key,value=line.split('=',1)
                    if key in fields:raise ValueError('Duplicate unit property')
                    fields[key]=value
                if set(fields)!={'Id','ActiveState'} or fields['Id'] not in unknown or fields['Id'] in states:
                    raise ValueError('Unknown unit readiness')
                states[fields['Id']]=fields['ActiveState']=='active'
            return states if set(states)==set(unknown) else unknown
        except (OSError,ValueError,subprocess.SubprocessError):return unknown

    def recovery(self,receipt):
        if not isinstance(receipt,str) or not TOKEN.fullmatch(receipt):raise ReceiptError('恢复凭证无效')
        record=self.record()
        if (not record or not hmac.compare_digest(record['receipt_digest'],hashlib.sha256(receipt.encode()).hexdigest())):
            raise ReceiptError('恢复凭证已失效，请重新登录')
        age=self.clock()-record['created']
        if age>3600:raise ReceiptError('恢复凭证已失效，请重新登录')
        try:changed=self.boot()!=record['boot_id']
        except (OSError,ValueError):
            return {'ok':True,'phase':'starting','boot_changed':None,'services_restored':False,'checks':{'boot_ready':False}}
        # A clock step backwards (e.g. boot without RTC/NTP) is not proof
        # that the bearer receipt is invalid. Await a trustworthy clock.
        if age<0:
            return {'ok':True,'phase':'starting','boot_changed':changed,'services_restored':False,'checks':{'clock_ready':False}}
        if record['phase']=='rebooting' and changed:
            restored=self._restored_units(record['expected_services'])
            try:
                live=self.probe()
                restored['radio_ready']=(live.get('demo') is False and type(live.get('now')) in (int,float) and -3<=self.clock()-live['now']<=3 and live.get('broker') is True and live.get('services')=={'host':'active','gateway':'active'} and live.get('modem',{}).get('open') is True)
            except (OSError,ValueError,http.client.HTTPException,subprocess.SubprocessError):restored['radio_ready']=False
            if 'netdata.service' in record['expected_services']:
                try:restored['monitor_http_ready']=self.monitor_probe() is True
                except (OSError,ValueError,http.client.HTTPException,subprocess.SubprocessError):restored['monitor_http_ready']=False
            if 'dmr-recording.service' in record['expected_services']:
                from .recording import component_healthy
                restored['recording_ready']=component_healthy(self.root) is True
            return {'ok':True,'phase':'recovered' if all(restored.values()) else 'starting','boot_changed':True,'services_restored':all(restored.values()),'checks':restored}
        expired=self.uptime()>=record['expires_uptime']
        return {'ok':True,'phase':'failed' if record['phase']=='failed' or (changed and record['phase']!='rebooting') or (not changed and expired and record['phase']!='rebooting') else record['phase'],
                'boot_changed':changed,'services_restored':False}



def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=('execute',));parser.parse_args()
    try:result=Power().execute()
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        logging.error('Confirmed reboot was not executed (%s, lock=%s): %s',type(error).__name__,getattr(error,'lock_name','none'),error)
        raise SystemExit('Power request did not complete; inspect administrator recovery status.') from None
    print(json.dumps(result))

if __name__=='__main__':main()
