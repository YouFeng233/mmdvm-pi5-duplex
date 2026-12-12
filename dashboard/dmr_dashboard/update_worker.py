"""Independent application maintenance coordinator; fixed services and paths only."""
import argparse
import array
from contextlib import contextmanager
import io
import struct
import stat
import zipfile
from http.client import HTTPConnection, HTTPException
import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import time
import uuid
from . import update_bundle as bundles
from .app_transaction import ApplicationTransaction, TransactionError, _atomic_json, _identifier
from .config_snapshot import create_snapshot
from .maintenance import configuration_lock, MaintenanceBusy

APPS = ('dmr-control.service', 'dmr-dashboard.service', 'dmr-oled.service')
TIMER = 'dmr-ids-update.timer'
RADIO = ('mmdvm-dmr-gateway.service','mmdvm-dmr-host.service')
BACKGROUND = ('dmr-ids-update.service', 'dmr-ids-refresh.service')
MANAGED = (*APPS, TIMER)
RECORDING_MAINTENANCE_SCHEMA = 1
RECORDING = ('dmr-recording.service','dmr-recording-prepare.service')
RECORDING_INTERFACE = {'schema':1,'rpc_schema':1,'local_store_schema':1,'decoder_abi':1,'archive_pause_schema':1}
RECORDING_DEFINITIONS = {'etc/systemd/system/dmr-recording.service': b'[Unit]\nDescription=Optional local DMR recording and playback service\nRequires=dmr-app-recover.service\nAfter=dmr-app-recover.service systemd-tmpfiles-setup.service local-fs.target\nStartLimitIntervalSec=120\nStartLimitBurst=5\n\n[Service]\nType=simple\nUser=dmr-recorder\nGroup=dmr-recorder\nEnvironment=PYTHONPATH=/opt/dmr-dashboard\nExecStart=/usr/bin/python3 -B -m dmr_dashboard.recording_service serve\nRestart=on-failure\nRestartSec=5\nTimeoutStopSec=25\nUMask=0077\nNice=10\nCPUQuota=50%\nCPUWeight=25\nIOWeight=10\nMemoryHigh=96M\nMemoryMax=128M\nTasksMax=24\nAmbientCapabilities=CAP_NET_RAW\nCapabilityBoundingSet=CAP_NET_RAW\nNoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=full\nProtectHome=true\nProtectKernelTunables=true\nProtectKernelModules=true\nProtectControlGroups=true\nRestrictSUIDSGID=true\nLockPersonality=true\nRestrictAddressFamilies=AF_UNIX AF_PACKET\nReadOnlyPaths=/run/lock\n\n[Install]\nWantedBy=multi-user.target\n', 'etc/systemd/system/dmr-recording-prepare.service': b'[Unit]\nDescription=Prepare the explicitly configured local DMR recording directory\nAfter=local-fs.target\n\n[Service]\nType=oneshot\nGroup=dmr-dashboard\nEnvironment=PYTHONPATH=/opt/dmr-dashboard\nExecStart=/usr/bin/python3 -B -m dmr_dashboard.recording_service prepare\nExecStartPost=/usr/bin/systemctl --no-block start dmr-recording.service\nUMask=0077\nNoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=full\nProtectHome=true\nProtectKernelTunables=true\nProtectControlGroups=true\n# This fixed root preparer must set SGID on the RPC directory.\n# The non-root recorder retains RestrictSUIDSGID=true.\nRestrictSUIDSGID=false\nCapabilityBoundingSet=CAP_CHOWN CAP_DAC_OVERRIDE CAP_FOWNER\nRestrictAddressFamilies=AF_UNIX\n', 'usr/lib/tmpfiles.d/dmr-recording.conf': b'f /run/lock/dmr-recording-writes.lock 0640 root dmr-recorder -\nd /run/dmr-recording 2750 dmr-recorder dmr-dashboard -\n'}

class WorkerError(ValueError):
    pass

class RecordingBusy(WorkerError):
    """Checked recorder activity refused before a maintenance task was created."""
    pass

@contextmanager
def sip_idle(root):
    """Exclude a linked SIP arm throughout install, including service stops."""
    import fcntl
    runtime = root/"run/dmr-sip-line"
    paired = os.path.lexists(root/"etc/mmdvm-dmr/sip-policy")
    try:
        fd = os.open(runtime,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    except FileNotFoundError:
        if paired:
            raise WorkerError("Cannot verify SIP standby")
        yield
        return
    try:
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise WorkerError("Disarm the SIP bridge before updating") from None
        try:
            state = bundles._read_regular(runtime/"state",32,trusted=False).strip()
        except (OSError,ValueError) as exc:
            raise WorkerError("Cannot verify SIP standby") from exc
        if state not in (b"offline",b"standby"):
            raise WorkerError("Finish SIP calls and disarm before updating")
        yield
    finally:
        os.close(fd)


@contextmanager
def referenced_units(units):
    """Keep only allowlisted units loaded across reset/start on one system bus."""
    if len(set(units))!=len(units) or any(u not in (*MANAGED,*BACKGROUND,*RADIO,*RECORDING) for u in units):
        raise WorkerError('Unknown maintenance service')
    if not units:
        yield;return
    import ctypes as C
    class BusError(C.Structure):
        _fields_=[('name',C.c_char_p),('message',C.c_char_p),('need_free',C.c_int)]
    lib=C.CDLL('libsystemd.so.0');bus=C.c_void_p();held=[]
    lib.sd_bus_open_system.argtypes=[C.POINTER(C.c_void_p)];lib.sd_bus_open_system.restype=C.c_int
    lib.sd_bus_set_method_call_timeout.argtypes=[C.c_void_p,C.c_uint64];lib.sd_bus_set_method_call_timeout.restype=C.c_int
    lib.sd_bus_call_method.argtypes=[C.c_void_p,C.c_char_p,C.c_char_p,C.c_char_p,C.c_char_p,C.POINTER(BusError),C.POINTER(C.c_void_p),C.c_char_p]
    lib.sd_bus_call_method.restype=C.c_int
    lib.sd_bus_error_free.argtypes=[C.POINTER(BusError)];lib.sd_bus_error_free.restype=None
    lib.sd_bus_close.argtypes=[C.c_void_p];lib.sd_bus_close.restype=None
    lib.sd_bus_unref.argtypes=[C.c_void_p];lib.sd_bus_unref.restype=C.c_void_p
    def call(method,unit):
        error=BusError()
        try:
            result=lib.sd_bus_call_method(bus,b'org.freedesktop.systemd1',b'/org/freedesktop/systemd1',
                b'org.freedesktop.systemd1.Manager',method,C.byref(error),None,b's',C.c_char_p(unit.encode('ascii')))
            if result<0:raise WorkerError('Systemd unit reference operation failed')
        finally:lib.sd_bus_error_free(C.byref(error))
    try:
        if lib.sd_bus_open_system(C.byref(bus))<0:raise WorkerError('Systemd reference connection unavailable')
        if lib.sd_bus_set_method_call_timeout(bus,5000000)<0:raise WorkerError('Systemd reference timeout unavailable')
        for unit in units:call(b'RefUnit',unit);held.append(unit)
        yield
    finally:
        try:
            for unit in reversed(held):
                try:call(b'UnrefUnit',unit)
                except (OSError,ValueError):logging.warning('Systemd unit reference cleanup deferred to connection close')
        finally:
            if bus.value:lib.sd_bus_close(bus);lib.sd_bus_unref(bus)

class SystemdServices:
    """No shell or user-supplied units; systemctl's completed stop kills the cgroup."""
    def __init__(self, runner=subprocess.run, *, referencer=None):
        self.runner=runner;self.referencer=referencer or referenced_units
    def preflight(self):
        # Verify the existing system-bus dependency before stopping any service.
        with self.referencer(APPS[:2]):pass
    def _run(self, args):
        result = self.runner(['/usr/bin/systemctl', *args], check=True, capture_output=True,
                             text=True, timeout=40)
        return result.stdout
    def state(self, unit):
        if unit not in (*MANAGED, *BACKGROUND, *RADIO, *RECORDING):raise WorkerError('Unknown maintenance service')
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
        self._validate(units)
        # Holding RefUnit prevents inactive oneshot garbage collection. This
        # also allows clearing retained start counters without guessing Result.
        # The preparer queues the recorder in ExecStartPost. A durable system
        # fence may have exhausted that child's restart limit after boot.
        reset_units=(*units,RECORDING[0]) if RECORDING[1] in units and RECORDING[0] not in units else units
        with self.referencer(reset_units):
            self._change('reset-failed',reset_units)
            self._change('start',units)
    @staticmethod
    def _validate(units):
        if len(set(units)) != len(units) or any(unit not in (*MANAGED,*BACKGROUND,*RADIO,*RECORDING) for unit in units):raise WorkerError('Unknown maintenance service')
    def _change(self, verb, units):
        self._validate(units)
        if units:self._run([verb, *units])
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


def recording_interface(value):
    return value==RECORDING_INTERFACE and all(type(v) is int for v in value.values())


def recording_status(root):
    """Read only fixed status RPC, with peer UID and descriptor validation."""
    import pwd
    received=[]
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(3);client.connect(str(Path(root)/'run/dmr-recording/service.sock'))
            _,uid,_=struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid!=pwd.getpwnam('dmr-recorder').pw_uid:raise WorkerError('Recorder identity changed')
            client.sendall(b'{"operation":"status","filters":{}}\n');client.shutdown(socket.SHUT_WR)
            data,ancillary,flags,_=client.recvmsg(65537,socket.CMSG_SPACE(4))
            for level,kind,value in ancillary:
                if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                    descriptors=array.array('i');descriptors.frombytes(value[:len(value)-len(value)%descriptors.itemsize]);received.extend(descriptors)
            if received or flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC):raise WorkerError('Unexpected recorder status descriptors')
            while b'\n' not in data and len(data)<=65536:
                part=client.recv(8192)
                if not part:break
                data+=part
            if not data.endswith(b'\n') or len(data)>65536:raise WorkerError('Invalid recorder status')
            result=bundles._json(data)
            if not isinstance(result,dict) or result.get('ok') is not True:raise WorkerError('Recorder status unavailable')
            return result
    finally:
        for fd in received:os.close(fd)


class RecordingMaintenance:
    """Optional recorder lifecycle; no local/NAS data or configuration migrations."""
    def __init__(self,root,services,*,probe=None):
        self.root=Path(root);self.services=services
        self.probe=probe or (lambda:recording_status(self.root))
    def pause_path(self):
        # /run/lock is commonly root-owned 1777. Sticky mode protects this
        # root-owned marker from other users; ordinary writable dirs do not.
        parent=self.root
        for name in ('run','lock'):
            parent=parent/name;info=parent.lstat()
            writable=bool(info.st_mode&0o022)
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid()
                or (writable and not (name=='lock' and info.st_mode&stat.S_ISVTX))):
                raise WorkerError('Unsafe recording maintenance lock directory')
        return parent/'dmr-recording-maintenance.json'
    def pause_id(self):
        path=self.pause_path()
        if not os.path.lexists(path):return None
        value=bundles._json(bundles._read_regular(path,1024,trusted=True,secret=True))
        if (not isinstance(value,dict) or set(value)!={'schema','maintenance_id'} or type(value['schema']) is not int
            or value['schema']!=1):raise WorkerError('Invalid recording maintenance pause')
        return _identifier(value['maintenance_id'])
    def pause(self,identifier):
        current=self.pause_id()
        if current is not None and current!=identifier:raise WorkerError('Another recording maintenance pause exists')
        _atomic_json(self.pause_path(),{'schema':1,'maintenance_id':_identifier(identifier)})
    def unpause(self,identifier):
        current=self.pause_id()
        if current is None:return
        if current!=identifier:raise WorkerError('Recording maintenance pause identity differs')
        path=self.pause_path();path.unlink();bundles._sync_directory(path.parent)
    def clear_completed_pause(self,base):
        current=self.pause_id()
        if current is None:return False
        from .system_updates import read_job
        system=read_job(self.root)
        if (system and system.get('schema')==2 and system['plan_id']==current and system['phase']=='succeeded'
            and system['packages_complete'] and system['recording_restored']):
            self.unpause(current);return True
        value=bundles._json(bundles._read_regular(Path(base)/'last-result.json',4096,trusted=True))
        if (not isinstance(value,dict) or type(value.get('schema')) is not int or value['schema']!=1
            or value.get('ok') is not True or value.get('maintenance_id')!=current
            or ((value.get('installed') is True)==(value.get('recovered') is True))):
            raise WorkerError('Recording pause has no durable completed maintenance result')
        self.unpause(current);return True
    def present(self):
        paths=[bundles._under(self.root,name) for name in RECORDING_DEFINITIONS]
        found=[os.path.lexists(path) for path in paths]
        if not any(found):
            if os.path.lexists(self.root/'run/dmr-recording/service.sock'):raise WorkerError('Unmanaged recording service')
            return False
        if not all(found):raise WorkerError('Incomplete recording component installation')
        for name,data in RECORDING_DEFINITIONS.items():
            if bundles._read_regular(bundles._under(self.root,name),16384,trusted=True)!=data:raise WorkerError('Unknown recording unit definition')
        for unit,user in zip(RECORDING,('dmr-recorder','')):
            values=self.describe(unit)
            action='serve' if user else 'prepare'
            command='argv[]=/usr/bin/python3 -B -m dmr_dashboard.recording_service '+action
            post='argv[]=/usr/bin/systemctl --no-block start dmr-recording.service'
            if (values.get('FragmentPath')!=str(self.root/'etc/systemd/system'/unit)
                or values.get('DropInPaths') or values.get('NeedDaemonReload')!='no'
                or values.get('User','') not in (user,'root' if not user else user)
                or command not in [p.strip(' {}') for p in values.get('ExecStart','').split(';')]
                or (post not in [p.strip(' {}') for p in values.get('ExecStartPost','').split(';')] if not user else bool(values.get('ExecStartPost')))):
                raise WorkerError('Recording service overrides or stale commands')
        return True
    def describe(self,unit):
        raw=self.services._run(['show',unit,'--property=FragmentPath,DropInPaths,NeedDaemonReload,ExecStart,ExecStartPost,User'])
        return dict(line.split('=',1) for line in raw.splitlines() if '=' in line)
    def enabled(self):
        # is-enabled exits nonzero for a valid disabled unit; use show instead.
        state=self.services._run(['show',RECORDING[0],'--property=UnitFileState']).strip()
        if state not in ('UnitFileState=enabled','UnitFileState=enabled-runtime','UnitFileState=disabled'):raise WorkerError('Unknown recording boot policy')
        return state!='UnitFileState=disabled'
    def current_supported(self):
        path=bundles._under(self.root,'opt/dmr-dashboard/dmr_dashboard/recording-interface.json')
        try:return recording_interface(bundles._json(bundles._read_regular(path,4096,trusted=True)))
        except (OSError,ValueError):return False
    @staticmethod
    def valid_state(state):
        return (isinstance(state,dict) and set(state)=={'schema','active','enabled','configuration_digest'}
                and type(state['schema']) is int and state['schema']==1 and type(state['active']) is bool
                and type(state['enabled']) is bool and
                ((isinstance(state['configuration_digest'],str) and len(state['configuration_digest'])==64
                  and all(c in '0123456789abcdef' for c in state['configuration_digest'])) if state['active'] else state['configuration_digest'] is None))
    @contextmanager
    def guard(self,timeout=.2):
        with configuration_lock(self.root/'run/lock/dmr-recording-writes.lock',timeout=timeout):yield
    def snapshot(self):
        if not self.present():return None
        if self.services.state(RECORDING[1]):raise WorkerError('Recording preparation is running; wait')
        active=self.services.state(RECORDING[0]);enabled=self.enabled();digest=None
        if active or enabled:
            if not self.current_supported():raise WorkerError('Current recording interface is unsupported')
        if active:
            status=self.probe();digest=status.get('configuration_digest')
            if (status.get('ready') is not True or type(status.get('active_writers')) is not int or status['active_writers']<0
                or type(status.get('queued_frames')) is not int or status['queued_frames']<0 or type(status.get('busy_io')) is not bool):
                raise WorkerError('Recording readiness is unknown')
            if status['active_writers'] or status['queued_frames'] or status['busy_io']:
                raise RecordingBusy('Recording or archive write is busy; wait')
        state={'schema':1,'active':active,'enabled':enabled,'configuration_digest':digest}
        if not self.valid_state(state):raise WorkerError('Recording readiness is unknown')
        return state
    def preflight(self,release,state):
        if state is None or not (state['active'] or state['enabled']):return
        files=release.manifest['files'];base='dmr_dashboard/'
        names=[base+'recording-interface.json',base+'recording_service.py',base+'recording_audio.py',base+'vocoder/libdmr-audio.so',base+'vocoder/build-result.json']
        if not set(names)<=files.keys():raise WorkerError('Candidate does not support the installed recorder')
        with zipfile.ZipFile(io.BytesIO(release._archive)) as archive:
            interface=bundles._json(archive.read('payload/'+names[0]));meta=bundles._json(archive.read('payload/'+names[4]))
            header=archive.read('payload/'+names[3])[:64]
        if (not recording_interface(interface) or not isinstance(meta,dict) or type(meta.get('schema')) is not int or meta['schema']!=1
            or type(meta.get('abi')) is not int or meta['abi']!=1 or meta.get('architecture')!='aarch64' or meta.get('native_abi_probe') is not True
            or meta.get('sha256')!=files[names[3]]['sha256'] or len(header)<64 or header[:7]!=b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<HH',header,16)!=(3,183)):
            raise WorkerError('Candidate recording decoder or interface is incompatible')
    def quiescent(self,state):
        if state is None:return True
        with self.guard():return not any(self.services.state(unit) for unit in RECORDING)
    def stop(self,state):
        if state is None:return
        # A surviving archive child retains SH until the actual NAS write ends.
        # Recovery waits boundedly; it never kills a writer to force the lock.
        with self.guard(timeout=180):
            self.services.stop(tuple(reversed(RECORDING)))
            if not self.quiescent(state):raise WorkerError('Recording processes remain after stop')
    def restore(self,state):
        if state is None:return
        if not self.present() or self.enabled()!=state['enabled']:raise WorkerError('Recording boot policy changed')
        if state['active']:
            if not self.current_supported():raise WorkerError('Restored application cannot run the recorder')
            # The root preparer does not acquire the updater lock. Its fixed
            # command prepares permissions and queues the non-root recorder.
            if not self.services.state(RECORDING[0]):self.services.start((RECORDING[1],))
        else:self.services.stop(tuple(reversed(RECORDING)))
    def healthy(self,state):
        if state is None:return True
        try:
            if self.enabled()!=state['enabled']:return False
            if not state['active']:return self.quiescent(state)
            if not self.services.state(RECORDING[0]):return False
            status=self.probe()
            return status.get('ready') is True and status.get('configuration_digest')==state['configuration_digest']
        except (OSError,ValueError,subprocess.SubprocessError):return False
    def wait_ready(self,state,attempts=30):
        for attempt in range(attempts):
            if self.healthy(state):return True
            if attempt+1<attempts:time.sleep(.5)
        return False


class UpdateWorker:
    def __init__(self, root=Path('/'), *, services=None, probe=None, health=None, recording=None):
        self.root=bundles._device_root(root)
        if self.root==Path('/') and os.geteuid()!=0:raise WorkerError('System administrator required')
        if services is None and self.root!=Path('/'):raise WorkerError('Fixture roots require simulated services')
        self.services=services if services is not None else SystemdServices()
        self.probe=probe or controller_capabilities
        self.health=health or application_health
        self.core=False
        self.recording=recording or RecordingMaintenance(self.root,self.services)
        self.recording_state=None
        self.tx=ApplicationTransaction(self.root,self._quiescent)
        self.base=bundles._under(self.root,'var/lib/dmr-updates')
        self.job=self.base/'job.json'
    def _lock(self):
        return configuration_lock(self.root/'run/lock/dmr-updates.lock',timeout=10)
    def _read(self):
        value=bundles._json(bundles._read_regular(self.job,16384,trusted=True))
        fields={'schema','id','stage_id','transaction_id','snapshot_id','sequence','version','original'}
        if not isinstance(value,dict) or set(value) not in (fields,fields|{'recording'}) or type(value['schema']) is not int or value['schema']!=1:raise WorkerError('Invalid maintenance journal')
        self.recording_state=value.get('recording')
        if 'recording' in value and not self.recording.valid_state(self.recording_state):raise WorkerError('Invalid recording maintenance state')
        if 'recording' not in value and self.recording.present():raise WorkerError('Recording component absent from legacy maintenance journal')
        for name in ('id','stage_id'):_identifier(value[name])
        for name in ('transaction_id','snapshot_id'):
            if value[name] is not None:_identifier(value[name])
        if not bundles._integer(value['sequence']) or value['sequence']<1 or not isinstance(value['version'],str) or not 1<=len(value['version'])<=128:raise WorkerError('Invalid maintenance release')
        if not isinstance(value['original'],dict) or set(value['original']) not in (set(MANAGED),set((*MANAGED,*RADIO))) or any(type(v) is not bool for v in value['original'].values()):raise WorkerError('Invalid maintenance service state')
        self.core=set(value['original'])==set((*MANAGED,*RADIO))
        return value
    def _save(self,record):_atomic_json(self.job,record)
    def _quiescent(self):
        return self.services.quiescent() is True and (not self.core or not any(self.services.state(u) for u in RADIO)) and self.recording.quiescent(self.recording_state)
    def _quiet(self):
        if not self._quiescent():raise WorkerError('Software services are not stopped')
    def _stop(self):
        self.recording.stop(self.recording_state)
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
        self.recording.restore(self.recording_state)
        if not self.recording.wait_ready(self.recording_state):raise WorkerError('Recording service was not restored')
    def _radio_health(self,original):
        if not self.core:return True
        if any(self.services.state(u)!=original[u] for u in RADIO):return False
        return not hasattr(self.services,'stable') or self.services.stable(tuple(u for u in RADIO if original[u]))
    def _finish(self,result):
        record=self._read()
        result.update(staged_id=record['stage_id'],version=record['version'],maintenance_id=record['id'])
        _atomic_json(self.base/'last-result.json',result)
        self.job.unlink();bundles._sync_directory(self.base)
        self.recording.unpause(record['id'])
        return result
    def install(self,stage_id):
        _identifier(stage_id)
        with self._lock(), sip_idle(self.root):
            if os.path.lexists(self.job) or os.path.lexists(self.tx.pending):raise WorkerError('Recover the interrupted maintenance job first')
            self.recording.clear_completed_pause(self.base)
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
            if hasattr(self.services,'preflight'):self.services.preflight()
            record={'schema':1,'id':uuid.uuid4().hex,'stage_id':stage_id,'transaction_id':None,'snapshot_id':None,
                    'sequence':release.manifest['sequence'],'version':release.manifest['version'],'original':original}
            try:
                with self.recording.guard():
                    self.recording_state=self.recording.snapshot()
                    self.recording.preflight(release,self.recording_state)
                    if self.recording_state is not None:record['recording']=self.recording_state
                    _atomic_json(self.base/'request.json',{'schema':1,'staged_id':stage_id})
                    self._save(record)
                    if self.recording_state is not None:self.recording.pause(record['id'])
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
                if not os.path.lexists(self.job):raise
                logging.exception('Application maintenance failed; attempting durable recovery')
                # BaseException deliberately models sudden process/power loss;
                # durable recovery handles it in a separate invocation.
                try:self._recover(record,boot=False)
                except Exception:
                    logging.exception('Application maintenance recovery failed; durable task retained')
                    raise WorkerError('Update stopped; durable maintenance recovery is required') from None
                raise WorkerError('Update failed; maintenance recovery completed') from None
    def _recover(self,record,*,boot):
        if boot:self._quiet()
        else:
            if hasattr(self.services,'preflight'):self.services.preflight()
            self._stop()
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
                cleared=self.recording.clear_completed_pause(self.base)
                return {'schema':1,'ok':True,'recovered':False,'recording_pause_cleared':cleared}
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
    except (MaintenanceBusy,RecordingBusy):parser.exit(75,'Application maintenance is temporarily busy; wait and retry.\n')
    except (OSError,ValueError,subprocess.SubprocessError):parser.exit(1,'Application maintenance did not complete; inspect local maintenance state.\n')
    print(json.dumps(result))

if __name__=='__main__':main()
