"""Independent application maintenance coordinator; fixed services and paths only."""
import argparse
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import uuid
from . import update_bundle as bundles
from .app_transaction import ApplicationTransaction, TransactionError, _atomic_json, _identifier
from .config_snapshot import create_snapshot
from .maintenance import configuration_lock

APPS = ('dmr-control.service', 'dmr-dashboard.service', 'dmr-oled.service')
TIMER = 'dmr-ids-update.timer'
RADIO = ('mmdvm-dmr-gateway.service','mmdvm-dmr-host.service')
BACKGROUND = ('dmr-ids-update.service', 'dmr-ids-refresh.service')
MANAGED = (*APPS, TIMER)

class WorkerError(ValueError):
    pass

class SystemdServices:
    """No shell or user-supplied units; systemctl's completed stop kills the cgroup."""
    def __init__(self, runner=subprocess.run):
        self.runner = runner
    def _run(self, args):
        result = self.runner(['/usr/bin/systemctl', *args], check=True, capture_output=True,
                             text=True, timeout=40)
        return result.stdout
    def state(self, unit):
        if unit not in (*MANAGED, *BACKGROUND, *RADIO):raise WorkerError('Unknown maintenance service')
        output = self._run(['show', unit, '--property=LoadState,ActiveState,SubState,MainPID,ControlPID,KillMode'])
        values = dict(line.split('=',1) for line in output.splitlines() if '=' in line)
        if values.get('LoadState') != 'loaded':raise WorkerError('Maintenance service is unavailable')
        if unit != TIMER and values.get('KillMode') != 'control-group':raise WorkerError('Service stop must kill its entire cgroup')
        state = values.get('ActiveState')
        if state not in ('active','inactive','failed'):raise WorkerError('Service is not in a stable state')
        if state != 'active' and unit != TIMER:
            stopped_substate='failed' if state=='failed' else 'dead'
            if values.get('SubState') != stopped_substate or values.get('MainPID') != '0' or values.get('ControlPID') != '0':
                raise WorkerError('Stopped service still has a process')
        return state == 'active'
    def stop(self, units):
        self._change('stop', units)
    def start(self, units):
        # A broken candidate can exhaust systemd's restart allowance. Clear only
        # the fixed managed units before starting the restored/candidate code.
        self._change('reset-failed', units)
        self._change('start', units)
    def _change(self, verb, units):
        if not units:return
        if len(set(units)) != len(units) or any(unit not in (*MANAGED,*BACKGROUND,*RADIO) for unit in units):raise WorkerError('Unknown maintenance service')
        self._run([verb, *units])
    def quiescent(self):
        return not any(self.state(unit) for unit in (*APPS,*BACKGROUND))
    def stable(self,units):
        def identities():
            value={}
            for unit in units:
                if unit not in RADIO or not self.state(unit):return None
                raw=self._run(['show',unit,'--property=InvocationID,NRestarts'])
                item=dict(line.split('=',1) for line in raw.splitlines() if '=' in line)
                if not item.get('InvocationID') or not item.get('NRestarts','').isdecimal():return None
                value[unit]=(item['InvocationID'],item['NRestarts'])
            return value
        before=identities()
        if before is None:return False
        for _ in range(6):
            time.sleep(0.5)
            if identities()!=before:return False
        return True



def controller_capabilities():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3);client.connect('/run/dmr-control/control.sock')
        client.sendall(b'{"operation":"maintenance_capabilities"}\n')
        content=b''
        while b'\n' not in content and len(content)<=8192:
            part=client.recv(4096)
            if not part:break
            content+=part
    if b'\n' not in content or len(content)>8192:raise WorkerError('Controller health response is invalid')
    value=bundles._json(content.split(b'\n',1)[0])
    if not isinstance(value,dict):raise WorkerError('Controller health response is invalid')
    return value


def coordinated(capabilities, version=None):
    return (isinstance(capabilities,dict) and capabilities.get('ok') is True and
            all(type(capabilities.get(key)) is int and capabilities[key]==1 for key in
                ('configuration_lock_schema','update_write_guard_schema',
                 'remote_configuration_lock_schema','remote_write_guard_schema')) and
            (version is None or capabilities.get('application_version') == version))


def application_health(version, attempts=15):
    """Fresh loopback requests, no proxy/redirect, bounded body and total retries."""
    for attempt in range(attempts):
        connection=HTTPConnection('127.0.0.1',8080,timeout=2)
        try:
            connection.request('GET','/api/health');response=connection.getresponse()
            raw=response.read(4097)
            value=bundles._json(raw) if len(raw)<=4096 else None
            if response.status==200 and isinstance(value,dict) and value.get('status')=='ready' and value.get('application_version')==version and coordinated(controller_capabilities(),version):return True
        except (OSError,ValueError,HTTPException):pass
        finally:connection.close()
        if attempt+1<attempts:time.sleep(0.5)
    return False


class UpdateWorker:
    def __init__(self, root=Path('/'), *, services=None, probe=None, health=None):
        self.root=bundles._device_root(root)
        if self.root==Path('/') and os.geteuid()!=0:raise WorkerError('System administrator required')
        if services is None and self.root!=Path('/'):raise WorkerError('Fixture roots require simulated services')
        self.services=services if services is not None else SystemdServices()
        self.probe=probe or controller_capabilities
        self.health=health or application_health
        self.core=False
        self.tx=ApplicationTransaction(self.root,self._quiescent)
        self.base=bundles._under(self.root,'var/lib/dmr-updates')
        self.job=self.base/'job.json'
    def _lock(self):
        return configuration_lock(self.root/'run/lock/dmr-updates.lock',timeout=10)
    def _read(self):
        value=bundles._json(bundles._read_regular(self.job,16384,trusted=True))
        fields={'schema','id','stage_id','transaction_id','snapshot_id','sequence','version','original'}
        if not isinstance(value,dict) or set(value)!=fields or type(value['schema']) is not int or value['schema']!=1:raise WorkerError('Invalid maintenance journal')
        for name in ('id','stage_id'):_identifier(value[name])
        for name in ('transaction_id','snapshot_id'):
            if value[name] is not None:_identifier(value[name])
        if not bundles._integer(value['sequence']) or value['sequence']<1 or not isinstance(value['version'],str) or not 1<=len(value['version'])<=128:raise WorkerError('Invalid maintenance release')
        if not isinstance(value['original'],dict) or set(value['original']) not in (set(MANAGED),set((*MANAGED,*RADIO))) or any(type(v) is not bool for v in value['original'].values()):raise WorkerError('Invalid maintenance service state')
        self.core=set(value['original'])==set((*MANAGED,*RADIO))
        return value
    def _save(self,record):_atomic_json(self.job,record)
    def _quiescent(self):
        return self.services.quiescent() is True and (not self.core or not any(self.services.state(u) for u in RADIO))
    def _quiet(self):
        if not self._quiescent():raise WorkerError('Software services are not stopped')
    def _stop(self):
        self.services.stop((TIMER,))
        self.services.stop((*reversed(APPS),*BACKGROUND,*(tuple(reversed(RADIO)) if self.core else ())))
        self._quiet()
    def _restore_services(self,record,*,include_timer=True):
        # Start in dependency order; never enable/disable a service or timer.
        desired=record['original']
        units=(*(RADIO if self.core else ()),*(MANAGED if include_timer else APPS))
        off=tuple(unit for unit in reversed(units) if not desired[unit])
        on=tuple(unit for unit in units if desired[unit])
        self.services.stop(off);self.services.start(on)
        if any(self.services.state(unit) is not desired[unit] for unit in units):raise WorkerError('Original service state was not restored')
    def _radio_health(self,original):
        if not self.core:return True
        if any(self.services.state(u)!=original[u] for u in RADIO):return False
        return not hasattr(self.services,'stable') or self.services.stable(tuple(u for u in RADIO if original[u]))
    def _finish(self,result):
        record=self._read()
        result.update(staged_id=record['stage_id'],version=record['version'])
        _atomic_json(self.base/'last-result.json',result)
        self.job.unlink();bundles._sync_directory(self.base)
        return result
    def install(self,stage_id):
        _identifier(stage_id)
        with self._lock():
            if os.path.lexists(self.job) or os.path.lexists(self.tx.pending):raise WorkerError('Recover the interrupted maintenance job first')
            from .system_updates import busy_or_dirty
            if busy_or_dirty(self.root):raise WorkerError('Recover system maintenance first')
            release=self.tx._verified_stage(stage_id)
            has_core=bool((release.profile or {}).get('components'))
            self.core=False
            if has_core:
                from .native_update import layout_ready,changed
                if not layout_ready(self.root):raise WorkerError('Install the managed native software layout first')
                self.core=changed(release.profile,self.root)
            original={unit:self.services.state(unit) for unit in (*MANAGED,*(RADIO if self.core else ()))}
            if self.core and original[RADIO[1]] and not original[RADIO[0]]:raise WorkerError('Start both radio services or stop the Host before a core update')
            if not all(original[unit] for unit in APPS[:2]):raise WorkerError('Dashboard and controller must be running before an update')
            if any(self.services.state(unit) for unit in BACKGROUND):raise WorkerError('Wait for the identity update to finish')
            capabilities=self.probe()
            if not coordinated(capabilities):raise WorkerError('Install coordinated maintenance components first')
            record={'schema':1,'id':uuid.uuid4().hex,'stage_id':stage_id,'transaction_id':None,'snapshot_id':None,
                    'sequence':release.manifest['sequence'],'version':release.manifest['version'],'original':original}
            _atomic_json(self.base/'request.json',{'schema':1,'staged_id':stage_id})
            self._save(record)
            try:
                self._stop()
                snapshot=create_snapshot(self.root,capability_probe=lambda:capabilities)
                record['snapshot_id']=snapshot['snapshot_id'];self._save(record)
                identifier=self.tx.prepare(stage_id,record['snapshot_id'])['transaction_id']
                record['transaction_id']=identifier;self._save(record)
                if has_core:
                    from .native_update import preflight
                    candidate=self.tx._paths(self.tx._read_record(identifier))[0]
                    preflight(candidate,release.profile,self.root)
                self.tx.activate(identifier)
                self._restore_services(record,include_timer=False)
                self.tx.commit(identifier,lambda version:self.health(version) and self._radio_health(original))
                self._restore_services(record)
                return self._finish({'schema':1,'ok':True,'installed':True,'version':record['version'],
                                     'sequence':record['sequence'],'configuration_restored':False})
            except Exception:
                # BaseException deliberately models sudden process/power loss;
                # durable recovery handles it in a separate invocation.
                try:self._recover(record,boot=False)
                except Exception:raise WorkerError('Update stopped; durable maintenance recovery is required') from None
                raise WorkerError('Update failed; maintenance recovery completed') from None
    def _recover(self,record,*,boot):
        if boot:self._quiet()
        else:self._stop()
        if os.path.lexists(self.tx.pending):
            transaction=self.tx._read_record()
            if transaction['stage_id']!=record['stage_id'] or (record['transaction_id'] is not None and transaction['id']!=record['transaction_id']):raise WorkerError('Application and maintenance journals differ')
            outcome=self.tx.recover()
            kept=outcome.get('kept_committed_program',False)
        elif record['transaction_id'] is not None and self.tx._marker(self.tx.target)==record['transaction_id']:
            state=bundles._json(bundles._read_regular(self.base/'state.json',65536,trusted=True))
            if not isinstance(state,dict) or type(state.get('schema')) is not int or state['schema']!=1 or not bundles._integer(state.get('highest_sequence')) or state['highest_sequence']<record['sequence']:raise WorkerError('Candidate commit cannot be proven')
            # Sequence proves the commit decision, not the current file bytes.
            # Reverify that exact committed release for integrity (not installation
            # admission), then check its tree. Never lower the persistent floor.
            key,key_id,floor=bundles._load_trust(self.root)
            archive=bundles._under(self.root,'var/lib/dmr-updates/staging/'+record['stage_id']+'/.archive.zip')
            verified=bundles.verify_bundle(archive,key,record['sequence']-1)
            if verified.manifest['key_id']!=key_id or verified.manifest['sequence']!=record['sequence'] or verified.manifest['version']!=record['version']:
                raise WorkerError('Committed release differs from maintenance journal')
            from .device_profile import require_compatible
            require_compatible(verified.profile,self.root)
            self.tx._check_tree(self.tx.target,{'id':record['transaction_id'],'manifest':verified.manifest})
            kept=True
        else:kept=False
        if not boot:self._restore_services(record)
        return self._finish({'schema':1,'ok':True,'recovered':True,'kept_committed_program':kept,
                             'configuration_restored':False,'boot_service_policy':boot})
    def recover(self,*,boot=False):
        with self._lock():
            if not os.path.lexists(self.job):
                if os.path.lexists(self.tx.pending):raise WorkerError('Orphan application transaction needs administrator recovery')
                return {'schema':1,'ok':True,'recovered':False}
            return self._recover(self._read(),boot=boot)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    install=sub.add_parser('install');install.add_argument('staged_id')
    recover=sub.add_parser('recover');recover.add_argument('--boot',action='store_true')
    args=parser.parse_args()
    try:
        worker=UpdateWorker()
        result=worker.install(args.staged_id) if args.action=='install' else worker.recover(boot=args.boot)
    except (OSError,ValueError,subprocess.SubprocessError):parser.exit(1,'Application maintenance did not complete; inspect local maintenance state.\n')
    print(json.dumps(result))

if __name__=='__main__':main()
