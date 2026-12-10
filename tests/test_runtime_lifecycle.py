"""Management lifecycle integration with real locks/files and a simulated manager.

Actual unit start/stop, bus ABI and SIGKILL recovery require the separate VM.
"""
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from test_runtime_bundle import RuntimeBundleFixture
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import runtime_lifecycle as lifecycle
import runtime_store as storage

class Cut(BaseException):pass

class Manager:
    def __init__(self,root):
        self.root=root;self.calls=[];self.held=False;self.fail_active=False
        self.states={}
        for n,unit in enumerate((*lifecycle.MANAGED,*lifecycle.RADIO,*lifecycle.WARM),1):
            v={k:'' for k in lifecycle.PROPERTIES}
            v.update(Id=unit,LoadState='loaded',ActiveState='active',SubState='running',MainPID=str(100+n),ControlPID='0',NRestarts='0',InvocationID=f'{n:032x}',KillMode='control-group',FragmentPath='/etc/systemd/system/'+unit,NeedDaemonReload='no',RefuseManualStop='no',Requires='dmr-app-recover.service sysinit.target system.slice -.mount',Wants='tmp.mount -.mount',Conflicts='shutdown.target')
            self.states[unit]=v
        self.states[lifecycle.WARM[0]].update(SubState='exited',MainPID='0')
    def state(self,unit):return copy.deepcopy(self.states[unit])
    def common(self,unit):return dict(Id=unit,LoadState='loaded',ActiveState='active',NeedDaemonReload='no',Job='')
    def power_state(self):return dict(Id=lifecycle.POWER_UNIT,LoadState='loaded',ActiveState='inactive',SubState='dead',MainPID='0',ControlPID='0',NeedDaemonReload='no',Job='')
    def stop(self,unit):
        assert self.held and unit in lifecycle.MANAGED
        self.calls.append(('stop',unit));self.states[unit].update(ActiveState='inactive',SubState='dead',MainPID='0')
    def start(self,unit):
        assert self.held and unit in lifecycle.MANAGED
        self.calls.append(('start',unit));self.states[unit].update(ActiveState='active',SubState='running',MainPID='999')
    @contextmanager
    def references(self):
        self.calls.append(('refs','open'));self.held=True
        try:yield
        finally:self.held=False;self.calls.append(('refs','close'))
    def version(self):return 'synthetic-v1'
    def fresh(self,tree,**kwargs):
        self.calls.append(('fresh',Path(tree).name))
        if self.fail_active and Path(tree).name=='dmr-updater' and 'runtime_release' in json.loads((tree/'runtime.json').read_text()):return 99
        return json.loads((tree/'runtime.json').read_text()).get('recording_maintenance_schema',0)
    def restored(self,root,original,version):
        for unit,active in original.items():assert (self.states[unit]['ActiveState']=='active')==active
        if original[lifecycle.MANAGED[1]]:assert version==self.version()
        self.calls.append(('restored',True))

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Requires Linux and real OpenSSL')
class RuntimeLifecycleTests(RuntimeBundleFixture):
    def setUp(self):
        super().setUp()
        import shutil
        self.root=self.work/'device';shutil.copytree(self.factory,self.root)
        (self.root/'run/lock').mkdir(parents=True)
        (self.root/'run/lock').chmod(0o1777)
        dpkg=self.root/'var/lib/dpkg';dpkg.mkdir()
        for name in ('lock','lock-frontend'):(dpkg/name).touch(mode=0o600)
        boot=self.root/'proc/sys/kernel/random';boot.mkdir(parents=True)
        (boot/'boot_id').write_text('12345678-1234-1234-1234-123456789abc\n')
        unitdir=self.root/'etc/systemd/system';unitdir.mkdir(parents=True)
        for unit in lifecycle.MANAGED:(unitdir/unit).write_bytes((Path(__file__).resolve().parents[1]/'deploy/systemd'/unit).read_bytes())
        (self.root/'etc/mmdvm-dmr').mkdir();(self.root/'etc/mmdvm-dmr/configured').write_text('synthetic')
        self.settings=self.root/'etc/mmdvm-dmr/settings.json';self.settings.write_text('{"synthetic":true}\n')
        auth=self.root/'var/lib/dmr-dashboard';auth.mkdir()
        import sqlite3
        db=sqlite3.connect(auth/'auth.sqlite')
        db.executescript("CREATE TABLE users (name TEXT PRIMARY KEY,salt TEXT NOT NULL,password TEXT NOT NULL); CREATE TABLE sessions (digest TEXT PRIMARY KEY,name TEXT,csrf TEXT,created REAL,touched REAL); INSERT INTO users VALUES ('synthetic','salt','password-hash');")
        db.commit();db.close();(auth/'auth.sqlite').chmod(0o600)
        (self.root/'usr/lib/dmr-updater/factory-application.json').write_text(json.dumps({'schema':1,'version':'0.1.0','sequence':17,'key_id':'a'*64,'archive_sha256':'b'*64,'files':{'dmr_dashboard/example.py':{'bytes':1,'sha256':'c'*64}}}))
        self.store=storage.RuntimeStore(self.root);self.backend=Manager(self.root)
        self.life=lifecycle.RuntimeLifecycle(self.store,backend=self.backend)
        self.before=self.store.inspect()['identity'];self.radio=lifecycle.radio_identity(self.backend.states)
    def install(self,**kwargs):
        return self.store.install(self.package,self.public,guard=self.life,health=self.life.health,**kwargs)
    def assert_radio(self):self.assertEqual(lifecycle.radio_identity(self.backend.states),self.radio)
    def saved_pause(self,managed=None):
        values,identity=self.life.snapshot()
        self.life.save({'schema':2,'phase':'quiescent','auth_users_sha256':self.life.accounts(),'boot_id':(self.root/'proc/sys/kernel/random/boot_id').read_text().strip(),'managed':managed or {u:True for u in lifecycle.MANAGED},'radio':identity,'protected':self.life.fingerprints(),'version':self.backend.version()})
        for u in lifecycle.MANAGED:self.backend.states[u].update(ActiveState='inactive',SubState='dead',MainPID='0')
    def recover(self):
        guard=lifecycle.RuntimeLifecycle(self.store,recovery=True,backend=self.backend)
        return self.store.recover(guard=guard)

    def test_pending_privacy_recovery_rejected_before_management_probe_or_stop(self):
        path=self.root/'etc/mmdvm-dmr/.RFPrivacy.pending'
        # A broken symlink is still an unresolved transaction, never absent.
        for linked in (False,True):
            with self.subTest(linked=linked):
                if linked:path.symlink_to('missing-private-journal')
                else:path.write_bytes(b'unknown-private-journal')
                before=self.store.state()
                with self.assertRaisesRegex(storage.RuntimeStoreError,'Privacy configuration recovery'):
                    self.install()
                self.assertEqual(self.store.state(),before)
                self.assertFalse(self.backend.calls)
                self.assertFalse(self.life.journal.exists());self.assert_radio()
                path.unlink()

    def power_record(self,phase='prepared',expires=100,boot=None):
        value={'schema':1,'id':'a'*32,'phase':phase,'boot_id':boot or (self.root/'proc/sys/kernel/random/boot_id').read_text().strip(),'created':1,'expires_uptime':expires,'confirmation_digest':'b'*64,'receipt_digest':'c'*64,'expected_services':list((*lifecycle.MANAGED,*lifecycle.RADIO))}
        path=self.root/'var/lib/dmr-updates/power-request.json'
        path.write_text(json.dumps(value));path.chmod(0o600);return path
    def assert_power_refused_before_pause(self):
        before=self.store.state()
        with self.assertRaises(lifecycle.LifecycleError):self.install()
        self.assertEqual(self.store.state(),before);self.assertFalse(self.backend.calls)
        self.assertFalse(self.life.journal.exists());self.assert_radio()
    def test_live_confirmation_and_even_expired_submitted_reboot_block_migration(self):
        for phase,expiry in (('prepared',200),('queued',1),('rebooting',1)):
            with self.subTest(phase=phase):
                self.power_record(phase,expiry)
                with patch.object(lifecycle.time,'monotonic',return_value=100):self.assert_power_refused_before_pause()
    def test_historical_power_receipts_are_preserved_without_blocking(self):
        for phase,expiry,boot in (('prepared',1,None),('failed',200,None),('queued',200,'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')):
            with self.subTest(phase=phase):
                path=self.power_record(phase,expiry,boot);raw=path.read_bytes()
                with patch.object(lifecycle.time,'monotonic',return_value=100):self.life.power_idle()
                self.assertEqual(path.read_bytes(),raw)
    def test_active_or_unknown_power_unit_blocks_even_without_request_file(self):
        original=self.backend.power_state
        for change in ({'ActiveState':'activating'},{'Job':'7'},{'ControlPID':'12'},{'NeedDaemonReload':'yes'},{'LoadState':'masked'}):
            with self.subTest(change=change):
                self.backend.power_state=lambda:{**original(),**change}
                self.assert_power_refused_before_pause()
    def test_absent_power_unit_is_safe_only_with_complete_inactive_state(self):
        original=self.backend.power_state
        self.backend.power_state=lambda:{**original(),'LoadState':'not-found'}
        self.life.power_idle()
        self.backend.power_state=lambda:{'LoadState':'not-found'}
        self.assert_power_refused_before_pause()
    def test_malformed_private_or_symlink_power_record_is_never_ignored(self):
        path=self.power_record();value=json.loads(path.read_text())
        for change in ({'schema':True},{'expected_services':[{}]},{'phase':'unknown'},{'expires_uptime':float('nan')}):
            with self.subTest(change=change):
                path.write_text(json.dumps({**value,**change}));self.assert_power_refused_before_pause()
        path.write_text(json.dumps(value));path.chmod(0o644)
        with self.assertRaises(storage.RuntimeBundleError):self.install()
        path.unlink();path.symlink_to('absent-power-request')
        with self.assertRaises(OSError):self.install()
        self.assertFalse(self.backend.calls);self.assertFalse(self.life.journal.exists());self.assert_radio()
    def test_power_query_preserves_option_separator_and_checks_missing_unit_exit(self):
        def runner(args,**kwargs):
            self.assertEqual(args[-2:],['--',lifecycle.POWER_UNIT])
            value=self.backend.power_state();value['LoadState']='not-found'
            return subprocess.CompletedProcess(args,1,''.join(k+'='+v+'\n' for k,v in value.items()))
        self.assertEqual(lifecycle.SystemdManagement(runner).power_state()['LoadState'],'not-found')

    def test_success_restores_management_under_references_and_keeps_radio(self):
        protected=self.life.fingerprints();self.install()
        self.assert_radio();self.assertEqual(self.life.fingerprints(),protected);self.assertFalse(self.life.journal.exists())
        self.assertEqual([c for c in self.backend.calls if c[0]=='stop'],[('stop',u) for u in reversed(lifecycle.MANAGED)])
        self.assertEqual([c for c in self.backend.calls if c[0]=='start'],[('start',u) for u in lifecycle.MANAGED])
        self.assertEqual(self.backend.calls[-1],('refs','close'))

    def test_health_failure_recovers_library_before_management_restarts(self):
        self.backend.fail_active=True
        with self.assertRaises(storage.RuntimeStoreError):self.install()
        self.assertEqual(self.store.inspect()['identity'],self.before);self.assertIsNone(self.store.state()['job'])
        self.assertFalse(self.life.journal.exists());self.assert_radio()

    def test_original_inactive_dashboard_stays_inactive(self):
        self.backend.states[lifecycle.MANAGED[1]].update(ActiveState='inactive',SubState='dead',MainPID='0')
        self.install()
        self.assertNotIn(('start',lifecycle.MANAGED[1]),self.backend.calls)
        self.assert_radio()

    def test_foreign_stop_propagation_rejected_before_any_service_stop(self):
        for field in ('RequiredBy','BoundBy','ConsistsOf','PropagatesStopTo','UpheldBy','TriggeredBy','OnFailure','OnSuccess'):
            with self.subTest(field=field):
                self.backend.states[lifecycle.MANAGED[0]][field]=lifecycle.RADIO[0]
                with self.assertRaises(lifecycle.LifecycleError):self.install()
                self.backend.states[lifecycle.MANAGED[0]][field]=''
        self.assertFalse(self.backend.calls);self.assertFalse(self.life.journal.exists());self.assert_radio()

    def test_unknown_start_dependency_or_conflict_rejected_before_pause(self):
        for field in ('Requires','Wants','Conflicts','ConflictedBy','BindsTo','Requisite','Upholds'):
            with self.subTest(field=field):
                unit=lifecycle.MANAGED[0];previous=self.backend.states[unit][field]
                self.backend.states[unit][field]+=' mmdvm-dmr-host.service'
                with self.assertRaises(lifecycle.LifecycleError):self.install()
                self.backend.states[unit][field]=previous
        self.assertFalse(self.backend.calls)

    def test_modified_unit_or_dropin_rejected_before_pause(self):
        path=self.root/'etc/systemd/system'/lifecycle.MANAGED[0];original=path.read_bytes();path.write_bytes(original+b'#changed\n')
        with self.assertRaises(lifecycle.LifecycleError):self.install()
        path.write_bytes(original);self.backend.states[lifecycle.MANAGED[0]]['DropInPaths']='/run/override.conf'
        with self.assertRaises(lifecycle.LifecycleError):self.install()
        self.assertFalse(self.backend.calls)

    def test_pending_update_refused_before_management_stops(self):
        (self.root/'var/lib/dmr-updates/job.json').write_text('{}')
        with self.assertRaises(storage.RuntimeStoreError):self.install()
        self.assertFalse(self.backend.calls);self.assertFalse(self.life.journal.exists())

    def test_running_or_changed_radio_refuses_before_pause(self):
        unit=lifecycle.RADIO[0];self.backend.states[unit]['ControlPID']='999'
        with self.assertRaises(lifecycle.LifecycleError):self.install()
        self.assertFalse(self.backend.calls)

    def test_warm_dependency_must_already_be_active(self):
        self.backend.states[lifecycle.WARM[0]].update(ActiveState='inactive',SubState='dead')
        with self.assertRaises(lifecycle.LifecycleError):self.install()
        self.assertFalse(self.backend.calls)

    def test_absent_package_lock_files_are_created_with_private_permissions(self):
        import stat
        for name in ('lock','lock-frontend'):(self.root/'var/lib/dpkg'/name).unlink()
        self.install()
        for name in ('lock','lock-frontend'):
            path=self.root/'var/lib/dpkg'/name
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        self.assert_radio()

    def test_dpkg_posix_lock_busy_refuses_before_management_pause(self):
        code="import fcntl,sys; f=open(sys.argv[1],'r+'); fcntl.lockf(f,fcntl.LOCK_EX); print('locked',flush=True); sys.stdin.read(1)"
        process=subprocess.Popen([sys.executable,'-B','-c',code,str(self.root/'var/lib/dpkg/lock-frontend')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            self.assertEqual(process.stdout.readline().strip(),'locked')
            with self.assertRaises(lifecycle.LifecycleError):self.install()
            self.assertFalse(self.backend.calls);self.assertFalse(self.life.journal.exists())
        finally:
            process.stdin.close();process.wait(timeout=10);process.stdout.close();process.stderr.close()

    def test_package_lock_symlink_refused_without_touching_management(self):
        path=self.root/'var/lib/dpkg/lock-frontend';path.unlink();path.symlink_to(self.settings)
        with self.assertRaises(OSError):self.install()
        self.assertFalse(self.backend.calls)

    def test_configuration_lock_busy_refuses_before_pause(self):
        import fcntl
        path=self.root/'run/lock/dmr-config.lock'
        with path.open('w') as held:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(lifecycle.LifecycleError):self.install()
        self.assertFalse(self.backend.calls)

    def test_old_worker_timeout_restores_management_without_tree_change(self):
        worker=self.root/'proc/12345';worker.mkdir();(worker/'cmdline').write_bytes(b'/usr/bin/python3\0/usr/lib/dmr-updater/entry.py\0recover\0')
        with patch.object(lifecycle.time,'monotonic',side_effect=[0,17]):
            with self.assertRaises(lifecycle.LifecycleError):self.install()
        self.assertEqual(self.store.inspect()['identity'],self.before);self.assertFalse(self.life.journal.exists())
        self.assert_radio()

    def test_persistent_pause_and_interrupted_swap_recover_original_states(self):
        self.saved_pause()
        with self.assertRaises(Cut):self.store.install(self.package,self.public,guard=lambda:empty_guard(),health=lambda *_:True,hook=lambda phase:(_ for _ in ()).throw(Cut()) if phase=='exchanged' else None)
        self.assertNotEqual(self.store.inspect()['identity'],self.before)
        result=self.recover();self.assertTrue(result['recovered'])
        self.assertEqual(self.store.inspect()['identity'],self.before);self.assertFalse(self.life.journal.exists())
        for unit in lifecycle.MANAGED:self.assertEqual(self.backend.states[unit]['ActiveState'],'active')
        self.assert_radio()

    def test_pause_without_runtime_job_can_recover_management(self):
        self.saved_pause({lifecycle.MANAGED[0]:True,lifecycle.MANAGED[1]:False})
        self.assertFalse(self.recover()['recovered'])
        self.assertEqual(self.backend.states[lifecycle.MANAGED[0]]['ActiveState'],'active')
        self.assertEqual(self.backend.states[lifecycle.MANAGED[1]]['ActiveState'],'inactive')
        self.assertFalse(self.life.journal.exists());self.assert_radio()

    def test_new_install_will_not_overwrite_existing_pause_journal(self):
        self.saved_pause();before=self.life.journal.read_bytes()
        with self.assertRaises(lifecycle.LifecycleError):self.install()
        self.assertEqual(self.life.journal.read_bytes(),before);self.assertFalse(self.backend.calls)

    def test_changed_configuration_retains_pause_until_restored(self):
        self.saved_pause();before=self.settings.read_bytes();self.settings.write_text('external change')
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertTrue(self.life.journal.exists())
        self.assertFalse(any(c[0]=='start' for c in self.backend.calls))
        self.settings.write_bytes(before);self.recover();self.assertFalse(self.life.journal.exists())

    def test_changed_same_boot_radio_identity_is_not_restarted_or_accepted(self):
        self.saved_pause();unit=lifecycle.RADIO[0];self.backend.states[unit]['NRestarts']='1'
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertTrue(self.life.journal.exists());self.assertFalse(self.backend.calls)

    def test_external_boot_uses_current_radio_identity_without_restarting_it(self):
        self.saved_pause();(self.root/'proc/sys/kernel/random/boot_id').write_text('87654321-4321-4321-4321-cba987654321')
        self.backend.states[lifecycle.RADIO[0]].update(MainPID='2345',InvocationID='a'*32)
        current=lifecycle.radio_identity(self.backend.states);self.recover()
        self.assertEqual(lifecycle.radio_identity(self.backend.states),current)
        self.assertFalse(self.life.journal.exists())

    def test_restore_allows_config_readers_but_still_excludes_writers(self):
        original=self.backend.restored
        def restored(root,managed,version):
            code="""import fcntl,sys
from pathlib import Path
root=Path(sys.argv[1])
with (root/'run/lock/dmr-config.lock').open('r+') as reader:
 fcntl.flock(reader,fcntl.LOCK_EX|fcntl.LOCK_NB)
with (root/'run/lock/dmr-updates.lock').open('r+') as writer:
 try:fcntl.flock(writer,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:pass
 else:raise AssertionError('Update writers were admitted during restoration')
print('readers-ready-writers-blocked')
"""
            result=subprocess.run([sys.executable,'-B','-c',code,str(root)],check=True,capture_output=True,text=True,timeout=10)
            self.assertEqual(result.stdout.strip(),'readers-ready-writers-blocked')
            return original(root,managed,version)
        self.backend.restored=restored;self.install()
        self.assertFalse(self.life.journal.exists());self.assert_radio()

    def change_auth(self,statement):
        import sqlite3
        db=sqlite3.connect(self.root/'var/lib/dmr-dashboard/auth.sqlite')
        try:db.execute(statement);db.commit()
        finally:db.close()
    def mark_resuming(self):
        value=self.life.load();value['phase']='resuming';self.life.save(value)
    def test_inactive_dashboard_without_auth_database_remains_inactive(self):
        self.backend.states[lifecycle.MANAGED[1]].update(ActiveState='inactive',SubState='dead',MainPID='0')
        path=self.root/'var/lib/dmr-dashboard/auth.sqlite';path.unlink()
        self.install();self.assertFalse(path.exists());self.assertFalse(self.life.journal.exists())
        self.assertNotIn(('start',lifecycle.MANAGED[1]),self.backend.calls);self.assert_radio()

    def test_resuming_allows_session_churn_but_preserves_account_digest(self):
        self.saved_pause();self.mark_resuming();before=self.life.accounts()
        self.change_auth("INSERT INTO sessions VALUES ('session','synthetic','csrf',1,1)")
        changed=(self.root/'var/lib/dmr-dashboard/auth.sqlite').read_bytes()
        self.assertEqual(self.life.accounts(),before);self.recover()
        self.assertEqual((self.root/'var/lib/dmr-dashboard/auth.sqlite').read_bytes(),changed)
        self.assertFalse(self.life.journal.exists());self.assert_radio()
    def test_resuming_never_accepts_changed_account_password(self):
        self.saved_pause();self.mark_resuming()
        self.change_auth("UPDATE users SET password='externally-changed'")
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertTrue(self.life.journal.exists());self.assertFalse(any(c[0]=='start' for c in self.backend.calls))
    def test_quiescent_session_change_is_still_refused(self):
        self.saved_pause()
        self.change_auth("INSERT INTO sessions VALUES ('session','synthetic','csrf',1,1)")
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertTrue(self.life.journal.exists())
    def test_legacy_journal_with_changed_auth_is_not_silently_upgraded(self):
        self.saved_pause();value=self.life.load();value.pop('phase');value.pop('auth_users_sha256');value['schema']=1;self.life.save(value)
        self.change_auth("INSERT INTO sessions VALUES ('session','synthetic','csrf',1,1)")
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertEqual(self.life.load()['schema'],1)

    def simulate_new_boot(self):
        (self.root/'proc/sys/kernel/random/boot_id').write_text('87654321-4321-4321-4321-abcdef123456\n')
        for n,unit in enumerate(lifecycle.RADIO,10):
            self.backend.states[unit].update(MainPID=str(300+n),InvocationID=f'{n:032x}')
        self.radio=lifecycle.radio_identity(self.backend.states)
        for unit in lifecycle.MANAGED:
            self.backend.states[unit].update(ActiveState='active',SubState='running',MainPID='450')
    def test_cross_boot_quiescent_auth_layout_preserves_accounts_and_bytes(self):
        self.saved_pause();before=self.life.accounts();self.simulate_new_boot()
        self.change_auth("INSERT INTO sessions VALUES ('boot-session','synthetic','csrf',1,1)")
        changed=(self.root/'var/lib/dmr-dashboard/auth.sqlite').read_bytes()
        self.recover()
        self.assertEqual(self.life.accounts(),before)
        self.assertEqual((self.root/'var/lib/dmr-dashboard/auth.sqlite').read_bytes(),changed)
        self.assertFalse(self.life.journal.exists());self.assert_radio()
    def test_cross_boot_password_change_is_refused_and_boot_evidence_retained(self):
        self.saved_pause();old=self.life.load();self.simulate_new_boot()
        self.change_auth("UPDATE users SET password='changed-across-boot'")
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertEqual(self.life.load()['boot_id'],old['boot_id'])
        self.assertEqual(self.life.load()['protected'],old['protected'])
        self.assertFalse(any(c[0]=='start' for c in self.backend.calls));self.assert_radio()
    def test_cross_boot_auth_permission_change_is_refused(self):
        self.saved_pause();old=self.life.load();self.simulate_new_boot()
        self.change_auth("INSERT INTO sessions VALUES ('boot-session','synthetic','csrf',1,1)")
        (self.root/'var/lib/dmr-dashboard/auth.sqlite').chmod(0o644)
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertEqual(self.life.load()['boot_id'],old['boot_id']);self.assert_radio()
    def test_cross_boot_other_configuration_change_is_not_acknowledged(self):
        self.saved_pause();old=self.life.load();self.simulate_new_boot()
        self.change_auth("INSERT INTO sessions VALUES ('boot-session','synthetic','csrf',1,1)")
        self.settings.write_bytes(b'{"changed":true}\n')
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertEqual(self.life.load()['protected'],old['protected'])
        self.assertEqual(self.life.load()['boot_id'],old['boot_id']);self.assert_radio()
    def test_failed_cross_boot_recovery_can_retry_without_rewriting_journal(self):
        self.saved_pause();old=self.life.load();self.simulate_new_boot()
        self.change_auth("INSERT INTO sessions VALUES ('boot-session','synthetic','csrf',1,1)")
        with patch.object(lifecycle.RuntimeLifecycle,'drain',side_effect=lifecycle.LifecycleError('Synthetic drain failure')):
            with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertEqual(self.life.load()['boot_id'],old['boot_id'])
        self.assertEqual(self.life.load()['protected'],old['protected'])
        self.recover();self.assertFalse(self.life.journal.exists());self.assert_radio()
    def test_cross_boot_legacy_journal_cannot_invent_account_proof(self):
        self.saved_pause();value=self.life.load();value.pop('phase');value.pop('auth_users_sha256');value['schema']=1;self.life.save(value)
        self.simulate_new_boot();self.change_auth("INSERT INTO sessions VALUES ('boot-session','synthetic','csrf',1,1)")
        with self.assertRaises(lifecycle.LifecycleError):self.recover()
        self.assertEqual(self.life.load()['schema'],1)
        self.assertEqual(self.life.load()['boot_id'],value['boot_id']);self.assert_radio()

    def test_root_mount_name_is_passed_after_option_separator(self):
        calls=[]
        def runner(args,**kwargs):
            calls.append(args)
            self.assertEqual(args[-2:],['--','-.mount'])
            return subprocess.CompletedProcess(args,0,'Id=-.mount\nLoadState=loaded\nActiveState=active\nNeedDaemonReload=no\nJob=\n')
        backend=lifecycle.SystemdManagement(runner=runner)
        self.assertEqual(backend.common('-.mount')['Id'],'-.mount')
        self.assertEqual(len(calls),1)

    def test_backend_cannot_mutate_any_radio_or_unknown_unit(self):
        backend=lifecycle.SystemdManagement(runner=lambda *a,**k:(_ for _ in ()).throw(AssertionError('No command')))
        for unit in (*lifecycle.RADIO,*lifecycle.WARM,'unknown.service'):
            with self.subTest(unit=unit):
                with self.assertRaises(lifecycle.LifecycleError):backend.stop(unit)
                with self.assertRaises(lifecycle.LifecycleError):backend.start(unit)

@contextmanager
def empty_guard():yield

if __name__=='__main__':unittest.main()