"""Real Linux directory exchange and durable runtime recovery, no live services."""
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import runtime_store as store
from test_runtime_bundle import RuntimeBundleFixture

class Interrupted(BaseException):pass

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Requires Linux and real OpenSSL')
class RuntimeStoreTests(RuntimeBundleFixture):
    def setUp(self):
        super().setUp();self.root=self.work/'device';shutil.copytree(self.factory,self.root)
        (self.root/'run/lock').mkdir(parents=True)
        # An explicitly configured synthetic device must never use factory install.
        self.protected={
            'etc/mmdvm-dmr/configured':b'yes\n',
            'etc/mmdvm-dmr/settings.json':b'{"synthetic":true}\n',
            'var/lib/dmr-dashboard/auth.sqlite':b'synthetic-auth-marker',
            'etc/dmr-updates/channel.json':b'{"name":"stable"}\n',
            'etc/dmr-updates/bootstrap.json':b'{"minimum_sequence":123}\n',
            'var/lib/dmr-updates/state.json':b'{"highest_sequence":123}\n',
        }
        for name,data in self.protected.items():
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
        # The legacy schema marker is enough for storage tests; an exact old
        # deployed source and systemd integration still need a separate VM run.
        path=self.root/(store.LIBRARY+'runtime.json');value=json.loads(path.read_text());value['recording_maintenance_schema']=0;path.write_text(json.dumps(value)+'\n')
        self.runtime=store.RuntimeStore(self.root);self.before=self.runtime.inspect()['identity'];self.events=[]
        self.launchers={n:(self.root/n).read_bytes() for n in store.LAUNCHERS}
    def guard(self):
        @contextmanager
        def checked():
            self.events.append('enter')
            try:yield
            finally:self.events.append('exit')
        return checked()
    def health(self,phase,path):
        self.events.append(phase)
        self.assertTrue((path/'runtime.json').is_file());return True
    def install(self,**kwargs):
        return self.runtime.install(self.package,self.public,guard=self.guard,health=self.health,**kwargs)
    def assert_protected(self):
        for name,data in self.protected.items():self.assertEqual((self.root/name).read_bytes(),data,name)
        for name,data in self.launchers.items():self.assertEqual((self.root/name).read_bytes(),data,name)
    def tearDown(self):
        self.assert_protected();super().tearDown()
    def cut(self,event):
        def hook(phase):
            if phase==event:raise Interrupted()
        return hook

    def test_install_and_explicit_rollback_keep_floor_and_private_data(self):
        result=self.install();self.assertTrue(result['installed']);self.assertNotEqual(self.runtime.inspect()['identity'],self.before)
        self.assertEqual(self.events,['enter','candidate','active','exit'])
        self.assertEqual(self.runtime.inspect()['metadata']['recording_maintenance_schema'],1)
        self.assertEqual(self.runtime.inspect()['metadata']['release_trust'],json.loads((self.factory/(store.LIBRARY+'runtime.json')).read_text())['release_trust'])
        result=self.runtime.rollback(guard=self.guard,health=self.health)
        self.assertTrue(result['rolled_back']);self.assertEqual(result['floor'],1)
        self.assertEqual(self.runtime.inspect()['identity'],self.before)
        self.assertEqual(self.runtime.inspect()['metadata']['recording_maintenance_schema'],0)
        with self.assertRaises(store.RuntimeBundleError):self.install()
        self.assertIsNone(self.runtime.state()['rollback'])

    def test_install_interruptions_restore_before_and_preserve_floor(self):
        for event in ('prepared','exchanged','validated'):
            with self.subTest(event=event):
                # Fresh independent configured roots so each cut is sequence 1.
                root=self.work/event;shutil.copytree(self.root,root);runtime=store.RuntimeStore(root)
                with self.assertRaises(Interrupted):runtime.install(self.package,self.public,guard=self.guard,health=self.health,hook=self.cut(event))
                self.assertTrue((root/'usr/lib/dmr-updater/entry.py').is_file())
                result=runtime.recover(guard=self.guard)
                self.assertTrue(result['recovered']);self.assertEqual(result['floor'],1)
                self.assertEqual(runtime.inspect()['identity'],self.before);self.assertIsNone(runtime.state()['job'])
                self.assertFalse(runtime.recover(guard=self.guard)['recovered'])
                self.assertEqual(runtime.state()['snapshots'][0]['status'],'aborted')

    def test_interrupted_explicit_rollback_can_abort_then_retry(self):
        self.install();installed=self.runtime.inspect()['identity']
        with self.assertRaises(Interrupted):self.runtime.rollback(guard=self.guard,health=self.health,hook=self.cut('exchanged'))
        self.assertEqual(self.runtime.inspect()['identity'],self.before)
        self.runtime.recover(guard=self.guard)
        self.assertEqual(self.runtime.inspect()['identity'],installed)
        self.runtime.rollback(guard=self.guard,health=self.health)
        self.assertEqual(self.runtime.inspect()['identity'],self.before)
        self.assertEqual(self.runtime.state()['floor'],1)

    def test_committed_install_does_not_recover_as_failure(self):
        with self.assertRaises(Interrupted):self.install(hook=self.cut('committed'))
        installed=self.runtime.inspect()['identity']
        self.assertFalse(self.runtime.recover(guard=self.guard)['recovered'])
        self.assertEqual(self.runtime.inspect()['identity'],installed)

    def test_active_health_failure_is_journaled_and_recoverable(self):
        def health(phase,path):return phase=='candidate'
        with self.assertRaises(store.RuntimeStoreError):self.runtime.install(self.package,self.public,guard=self.guard,health=health)
        self.assertIsNotNone(self.runtime.state()['job'])
        self.runtime.recover(guard=self.guard);self.assertEqual(self.runtime.inspect()['identity'],self.before)

    def test_candidate_preflight_failure_does_not_exchange(self):
        with self.assertRaises(store.RuntimeStoreError):self.runtime.install(self.package,self.public,guard=self.guard,health=lambda *_:False)
        self.assertEqual(self.runtime.inspect()['identity'],self.before)
        self.runtime.recover(guard=self.guard);self.assertEqual(self.runtime.state()['floor'],1)

    def test_launcher_changes_are_refused_before_staging(self):
        name=next(iter(store.LAUNCHERS));path=self.root/name;old=path.read_bytes();path.write_bytes(old+b'#changed\n')
        try:
            with self.assertRaises(store.RuntimeStoreError):self.install()
            self.assertFalse(list(self.runtime.parent.glob('.dmr-runtime-*')))
        finally:path.write_bytes(old)

    def test_installed_recorder_or_application_job_refused(self):
        for name in ('etc/systemd/system/dmr-recording.service','var/lib/dmr-updates/job.json','var/lib/dmr-updates/system-job.json'):
            with self.subTest(name=name):
                path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'synthetic')
                try:
                    with self.assertRaises(store.RuntimeStoreError):self.install()
                    self.assertFalse(list(self.runtime.parent.glob('.dmr-runtime-*')))
                finally:path.unlink()

    def test_existing_global_update_lock_refuses_install(self):
        with self.runtime.lock():
            with self.assertRaises(store.RuntimeStoreError):self.install()
        self.assertEqual(self.runtime.inspect()['identity'],self.before)

    def test_unfinished_runtime_job_refuses_second_install(self):
        with self.assertRaises(Interrupted):self.install(hook=self.cut('prepared'))
        with self.assertRaises(store.RuntimeStoreError):self.install()
        self.runtime.recover(guard=self.guard)

    def test_symlink_directory_and_extra_library_file_refused(self):
        path=self.runtime.library/'unexpected';path.write_text('keep')
        try:
            with self.assertRaises(store.RuntimeStoreError):self.install()
            self.assertEqual(path.read_text(),'keep')
        finally:path.unlink()
        dashboard=self.runtime.library/'dmr_dashboard';moved=self.runtime.parent/'moved';dashboard.rename(moved);dashboard.symlink_to(moved,target_is_directory=True)
        try:
            with self.assertRaises(store.RuntimeStoreError):self.install()
        finally:dashboard.unlink();moved.rename(dashboard)

    def test_corrupted_backup_is_retained_and_never_used(self):
        self.install();value=self.runtime.state();path=self.runtime.parent/value['rollback']['slot']/'entry.py'
        path.write_bytes(b'corrupted backup')
        with self.assertRaises(store.RuntimeStoreError):self.runtime.rollback(guard=self.guard,health=self.health)
        self.assertTrue(path.exists());self.assertIsNone(self.runtime.state()['job'])

    def test_corrupted_interrupted_state_refuses_guessing(self):
        with self.assertRaises(Interrupted):self.install(hook=self.cut('exchanged'))
        value=self.runtime.state();path=self.runtime.parent/value['job']['slot']/'entry.py';path.write_bytes(b'corrupt')
        with self.assertRaises(store.RuntimeStoreError):self.runtime.recover(guard=self.guard)
        self.assertIsNotNone(self.runtime.state()['job']);self.assertTrue(path.exists())

    def test_no_nonatomic_fallback_when_exchange_unsupported(self):
        with patch.object(store,'exchange',side_effect=OSError('unsupported')):
            with self.assertRaises(OSError):self.install()
        self.assertEqual(self.runtime.inspect()['identity'],self.before)
        self.runtime.recover(guard=self.guard)

    def test_second_release_and_rollback_preserve_independent_floor(self):
        self.install();first=self.runtime.inspect()['identity']
        second=self.work/'release2.zip'
        store.verify(self.package,self.public)
        from runtime_bundle import build
        build(self.factory,self.key,second,'0.1.2-dev.5',2,self.targets)
        self.runtime.install(second,self.public,guard=self.guard,health=self.health)
        self.assertEqual(self.runtime.state()['floor'],2)
        self.runtime.rollback(guard=self.guard,health=self.health)
        self.assertEqual(self.runtime.inspect()['identity'],first)
        self.assertEqual(self.runtime.state()['floor'],2)
        with self.assertRaises(store.RuntimeBundleError):self.runtime.install(second,self.public,guard=self.guard,health=self.health)

    def test_interrupted_rollback_before_exchange_or_after_validation(self):
        self.install();installed=self.runtime.inspect()['identity']
        for event in ('prepared','validated'):
            with self.subTest(event=event):
                with self.assertRaises(Interrupted):self.runtime.rollback(guard=self.guard,health=self.health,hook=self.cut(event))
                self.runtime.recover(guard=self.guard)
                self.assertEqual(self.runtime.inspect()['identity'],installed)
                self.assertEqual(self.runtime.state()['floor'],1)
        self.runtime.rollback(guard=self.guard,health=self.health)
        self.assertEqual(self.runtime.inspect()['identity'],self.before)

    def test_interrupted_recovery_can_repeat_after_actual_exchange(self):
        self.install();installed=self.runtime.inspect()['identity']
        with self.assertRaises(Interrupted):self.runtime.rollback(guard=self.guard,health=self.health,hook=self.cut('exchanged'))
        original=store.exchange
        def exchanged_then_cut(*args):original(*args);raise Interrupted()
        with patch.object(store,'exchange',side_effect=exchanged_then_cut):
            with self.assertRaises(Interrupted):self.runtime.recover(guard=self.guard)
        self.assertEqual(self.runtime.inspect()['identity'],installed)
        self.assertTrue(self.runtime.recover(guard=self.guard)['recovered'])
        self.assertEqual(self.runtime.inspect()['identity'],installed)
        self.assertIsNotNone(self.runtime.state()['rollback'])

    def test_recovery_is_allowed_at_snapshot_directory_limit(self):
        with self.assertRaises(Interrupted):self.install(hook=self.cut('exchanged'))
        for n in range(32):(self.runtime.parent/('.dmr-runtime-'+f'{n:032x}')).mkdir()
        self.assertTrue(self.runtime.recover(guard=self.guard)['recovered'])
        self.assertEqual(self.runtime.inspect()['identity'],self.before)

    def test_bad_state_type_and_traversal_are_refused(self):
        value=self.runtime.state();value['floor']=True;self.runtime.save(value)
        with self.assertRaises(store.RuntimeStoreError):self.runtime.state()
        value['floor']=0;value['job']={'slot':'../../private','before':'a'*64,'after':'b'*64,'action':'install'};self.runtime.save(value)
        with self.assertRaises(store.RuntimeStoreError):self.runtime.recover(guard=self.guard)

    def test_snapshot_limit_blocks_install_but_allows_rollback(self):
        self.install()
        for n in range(32):(self.runtime.parent/('.dmr-runtime-'+f'{n:032x}')).mkdir()
        with self.assertRaises(store.RuntimeStoreError):self.install()
        self.runtime.rollback(guard=self.guard,health=self.health)
        self.assertEqual(self.runtime.inspect()['identity'],self.before)

if __name__=='__main__':unittest.main()