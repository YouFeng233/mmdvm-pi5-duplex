import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import types
import unittest
from dmr_dashboard.recording_config import DEFAULTS,load,prepare
from dmr_dashboard.recording_catalog import Catalog
from dmr_dashboard.recording_component import EXPECTED
from dmr_dashboard.recording_manager import Manager
from dmr_dashboard.recording_service import configuration_digest
from dmr_dashboard.recording_dmr import parse
from test_recording_dmr import packet

class Commands:
    def __init__(self,root):
        self.root=root;self.commands=[];self.catalog=Catalog(DEFAULTS,root=root,wall=lambda:1700000000)
        self.state='active';self.queue=0;self.io=False;self.prepare_fail=False;self.prepare_timeout=False
        self.thread=None;self.background_error=None;self.archive_worker={'busy':False,'foreign_worker':False,'warning':''}
    def status(self):
        if self.catalog is None:raise OSError('specific component still starting')
        return {**self.catalog.status(),'ready':True,'queued_frames':self.queue,'busy_io':self.io,
                'configuration_digest':configuration_digest(self.catalog.config),'archive_worker':self.archive_worker}
    def start(self):
        self.catalog=Catalog(load(self.root),root=self.root,wall=lambda:1700000000);self.state='active'
    def prepared_start(self):
        try:self.start()
        except BaseException as error:self.background_error=error;self.state='failed'
    def run(self,command,**kwargs):
        self.commands.append(command)
        args=command[1:]
        if args[0]=='show':
            name=args[1];action='serve' if name=='dmr-recording.service' else 'prepare'
            user='dmr-recorder' if action=='serve' else ''
            data={'ActiveState':self.state,'FragmentPath':str(self.root/'etc/systemd/system'/name),
                  'User':user,'ExecStart':'{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -B -m dmr_dashboard.recording_service '+action+' ; }',
                  'ExecStartPost':'{ path=/usr/bin/systemctl ; argv[]=/usr/bin/systemctl --no-block start dmr-recording.service ; }' if action=='prepare' else ''}
            return subprocess.CompletedProcess(command,0,'\n'.join(k+'='+v for k,v in data.items()),'')
        if args==['stop','dmr-recording.service']:
            if self.catalog:self.catalog.close();self.catalog=None
            self.state='inactive'
        elif args==['start','dmr-recording-prepare.service']:
            if self.prepare_fail:raise subprocess.CalledProcessError(1,command)
            prepare(self.root,account=types.SimpleNamespace(pw_uid=os.geteuid(),pw_gid=os.getegid()))
            self.thread=threading.Thread(target=self.prepared_start);self.thread.start()
            if self.prepare_timeout:raise subprocess.TimeoutExpired(command,15)
        elif args==['start','dmr-recording.service']:self.start()
        else:raise AssertionError('Forbidden synthetic system command: '+repr(command))
        return subprocess.CompletedProcess(command,0,'','')
    def close(self):
        if self.thread:self.thread.join(timeout=5);assert not self.thread.is_alive()
        if self.background_error:raise self.background_error
        if self.catalog:
            for h in list(self.catalog.current.active.values()):self.catalog.current.abort(h,'test_cleanup')
            self.catalog.close()

class ManagerTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        (self.root/'etc/mmdvm-dmr').mkdir(parents=True)
        for name,data in EXPECTED.items():
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);path.chmod(0o644)
        self.commands=Commands(self.root)
        self.manager=Manager(self.root,runner=self.commands.run,probe=self.commands.status,
                             account=types.SimpleNamespace(pw_uid=os.geteuid(),pw_gid=os.getegid()))
    def tearDown(self):self.commands.close();self.temp.cleanup()
    def test_explicit_authorization_save_and_only_recorder_service_control(self):
        result=self.manager.apply({'enabled':True,'channels':[{'slot':1,'target':9,'private':False,'direction':'RF'}]})
        self.assertTrue(result['ready']);self.assertFalse(result['radio_restarted'])
        config=load(self.root)
        self.assertTrue(config['enabled']);self.assertEqual(config['channels'][0]['target'],9)
        self.assertEqual((self.root/'etc/mmdvm-dmr/recording.json').stat().st_mode&0o777,0o640)
        self.assertTrue(self.manager.status()['ready'])
        self.assertFalse(any('mmdvm' in str(command) or 'reboot' in str(command) for command in self.commands.commands))
    def test_persistent_system_fence_blocks_config_before_any_service_change(self):
        marker=self.root/'var/lib/dmr-recording-maintenance/system.json';marker.parent.mkdir(mode=0o755);marker.write_text('pending')
        before=load(self.root)
        with self.assertRaisesRegex(ValueError,'系统软件维护尚未完成'):self.manager.apply({'retention_days':0})
        self.assertEqual(load(self.root),before)
        self.assertFalse(any(command[1]=='stop' for command in self.commands.commands))
    def test_invalid_authorization_and_busy_writer_do_not_stop_service(self):
        with self.assertRaises(ValueError):self.manager.apply({'enabled':True})
        h=self.commands.catalog.current.start(parse(packet()),'RF',0)
        with self.assertRaises(OSError):self.manager.apply({'retention_days':0})
        self.assertFalse(any(command[1]=='stop' for command in self.commands.commands))
        self.commands.catalog.current.abort(h,'test_cleanup')
    def test_queued_frames_or_maintenance_block_configuration(self):
        for field in ('queue','io'):
            setattr(self.commands,field,1 if field=='queue' else True)
            with self.assertRaises(ValueError):self.manager.apply({'retention_days':0})
            setattr(self.commands,field,0 if field=='queue' else False)
        self.assertFalse(any(command[1]=='stop' for command in self.commands.commands))
    def test_prepare_failure_restores_previous_config_and_releases_write_lock(self):
        self.commands.prepare_fail=True
        with self.assertRaises(OSError):self.manager.apply({'directory':'/srv/new-recordings'})
        self.assertEqual(load(self.root)['directory'],DEFAULTS['directory'])
        self.assertEqual(self.commands.state,'active')
    def test_prepare_observation_timeout_follows_same_live_job(self):
        self.commands.prepare_timeout=True
        result=self.manager.apply({'directory':'/srv/new-recordings'})
        self.assertTrue(result['starting'])
        self.commands.thread.join(timeout=5)
        self.assertFalse(self.commands.thread.is_alive())
        self.assertEqual(load(self.root)['directory'],'/srv/new-recordings')
        self.assertTrue(self.manager.status()['ready'])
        starts=[cmd for cmd in self.commands.commands if cmd[1]=='start']
        self.assertEqual(starts,[['/usr/bin/systemctl','start','dmr-recording-prepare.service']])
    def test_directory_change_retains_old_recordings_and_registers_identity(self):
        store=self.commands.catalog.current
        h=store.start(parse(packet()),'RF',0);store.write(h,bytes(960));store.finish(h,{'ended_reason':'ptt_release'})
        self.manager.apply({'directory':'/srv/new-recordings'})
        self.assertEqual(self.commands.catalog.status()['recordings'],1)
        fd,_=self.commands.catalog.open_audio(h['id']);os.close(fd)
        self.assertEqual(len(load(self.root)['previous']),2)
    def test_foreign_nonempty_target_is_not_adopted_or_deleted(self):
        folder=self.root/'srv/foreign';folder.mkdir(parents=True);(folder/'keep').write_text('keep')
        with self.assertRaises(ValueError):self.manager.apply({'directory':'/srv/foreign'})
        self.assertEqual((folder/'keep').read_text(),'keep')
        self.assertFalse(any(cmd[1]=='stop' for cmd in self.commands.commands))
    def test_unknown_unit_prevents_root_service_actions(self):
        unit=self.root/'etc/systemd/system/dmr-recording.service';unit.write_text('ExecStart=/bin/false')
        with self.assertRaises(ValueError):self.manager.apply({'retention_days':0})
        self.assertEqual(self.commands.commands,[])


    def test_nfs_destination_changes_and_disable_never_retarget_or_delete_pending(self):
        import json
        self.manager.apply({'enabled':True,'channels':[{'slot':1,'target':9,'private':False,'direction':'RF'}],
                            'nfs_enabled':True,'nfs_source':'first:/archive','nfs_directory':'/mnt/first/recordings'})
        def record():
            catalog=self.commands.catalog
            h=catalog.start(parse(packet()),'RF',0);catalog.write(h,bytes([1,0])*480)
            catalog.finish(h,{'ended_reason':'ptt_release'});return h['id']
        first=record()
        self.manager.apply({'nfs_source':'second:/archive','nfs_directory':'/mnt/second/recordings'})
        second=record()
        self.manager.apply({'nfs_enabled':False})
        third=record();store=self.commands.catalog.current
        rows={identifier:json.loads(meta) for identifier,meta in store.db.execute('SELECT id,metadata FROM recordings')}
        self.assertEqual(rows[first]['archive_target'],{'directory':'/mnt/first/recordings','source':'first:/archive'})
        self.assertEqual(rows[second]['archive_target'],{'directory':'/mnt/second/recordings','source':'second:/archive'})
        self.assertFalse(rows[third]['archive_required']);self.assertNotIn('archive_target',rows[third])
        self.assertEqual(self.manager.status()['pending_archive'],2)
        self.assertFalse(store.delete_completed(first));self.assertFalse(store.delete_completed(second))
    def test_archive_shared_guard_prevents_root_reconfiguration_before_stop(self):
        from dmr_dashboard.recording_store import shared_write_lock
        with shared_write_lock(self.root/'run/lock/dmr-recording-writes.lock'):
            with self.assertRaises(OSError):self.manager.apply({'nfs_enabled':True,'nfs_source':'synthetic:/archive'})
        self.assertFalse(any(cmd[1]=='stop' for cmd in self.commands.commands))
    def test_archive_busy_and_pending_state_are_forwarded_to_admin_ui(self):
        self.commands.io=True
        self.commands.archive_worker={'busy':True,'foreign_worker':True,'warning':'前一归档进程仍在处理，等待完成'}
        value=self.manager.status()
        self.assertFalse(value['can_apply']);self.assertTrue(value['busy_io'])
        self.assertEqual(value['archive_worker'],self.commands.archive_worker)
        self.assertEqual(value['pending_archive'],0)
