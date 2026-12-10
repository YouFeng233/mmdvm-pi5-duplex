"""Fixed legacy CRLF launcher, real filesystem exchanges and durable recovery."""
from contextlib import nullcontext
import json,os,shutil,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import runtime_store as store
import runtime_bundle as bundle
from test_runtime_bundle import RuntimeBundleFixture

class Cut(BaseException):pass

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Requires Linux and real OpenSSL')
class LauncherNormalizationTests(unittest.TestCase):
    setUpClass=classmethod(RuntimeBundleFixture.setUpClass.__func__)
    tearDownClass=classmethod(RuntimeBundleFixture.tearDownClass.__func__)
    def setUp(self):
        RuntimeBundleFixture.setUp(self)
        self.root=self.work/'device';shutil.copytree(self.factory,self.root)
        (self.root/'run/lock').mkdir(parents=True);(self.root/'run/lock').chmod(0o1777)
        self.set_launcher(self.root,store.SYSTEM_LAUNCHER,store.SYSTEM_CRLF)
        meta=self.root/(store.LIBRARY+'runtime.json');v=json.loads(meta.read_text());v['recording_maintenance_schema']=0;meta.write_text(json.dumps(v)+'\n')
        self.runtime=store.RuntimeStore(self.root);self.before=self.runtime.inspect()['identity']
        self.protected={'etc/mmdvm-dmr/settings.json':b'{"synthetic":true}\n','var/lib/dmr-updates/state.json':b'{"highest_sequence":55}\n','etc/dmr-updates/bootstrap.json':b'{"synthetic_trust":true}\n'}
        for n,data in self.protected.items():
            p=self.root/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        self.app=(self.root/'usr/local/sbin/dmr-app-update').read_bytes()
    def tearDown(self):
        for n,data in self.protected.items():self.assertEqual((self.root/n).read_bytes(),data)
        self.assertEqual((self.root/'usr/local/sbin/dmr-app-update').read_bytes(),self.app)
        RuntimeBundleFixture.tearDown(self)
    @staticmethod
    def set_launcher(root,name,data):
        path=root/name;path.write_bytes(data);path.chmod(0o755)
        meta=root/(store.LIBRARY+'runtime.json');v=json.loads(meta.read_text());v['files_sha256'][name]=bundle.digest(data);meta.write_text(json.dumps(v)+'\n')
    @staticmethod
    def cut(event):
        def hook(phase):
            if phase==event:raise Cut()
        return hook
    def install(self,runtime=None,**kwargs):
        return (runtime or self.runtime).install(self.package,self.public,guard=nullcontext,health=lambda *_:True,**kwargs)
    def test_signed_install_and_explicit_rollback_restore_exact_generations(self):
        self.assertTrue(self.install()['installed'])
        self.assertEqual((self.root/store.SYSTEM_LAUNCHER).read_bytes(),store.SYSTEM_LF)
        current=self.runtime.inspect(physical=True);self.assertNotEqual(current['identity'],self.before)
        state=self.runtime.state();self.assertEqual(state['schema'],2);self.assertTrue(state['rollback'][store.EOL_FLAG])
        self.assertEqual(self.runtime.inspect(self.runtime.parent/state['rollback']['slot'])['identity'],self.before)
        self.assertTrue(self.runtime.rollback(guard=nullcontext,health=lambda *_:True)['rolled_back'])
        self.assertEqual(self.runtime.inspect(physical=True)['identity'],self.before)
        self.assertEqual((self.root/store.SYSTEM_LAUNCHER).read_bytes(),store.SYSTEM_CRLF)
        self.assertEqual(self.runtime.state()['floor'],1)
        with self.assertRaises(bundle.RuntimeBundleError):self.install()
    def test_every_install_cut_restores_original_bytes_without_floor_rollback(self):
        for phase in ('prepared','exchanged','launcher_staged','launcher_replaced','validated'):
            with self.subTest(phase=phase):
                root=self.work/phase;shutil.copytree(self.root,root);runtime=store.RuntimeStore(root)
                with self.assertRaises(Cut):self.install(runtime,hook=self.cut(phase))
                self.assertTrue(runtime.recover(guard=nullcontext)['recovered'])
                self.assertEqual(runtime.inspect(physical=True)['identity'],self.before)
                self.assertEqual((root/store.SYSTEM_LAUNCHER).read_bytes(),store.SYSTEM_CRLF)
                self.assertEqual(runtime.state()['floor'],1);self.assertIsNone(runtime.state()['job'])
                self.assertFalse(list((root/'usr/local/sbin').glob('.dmr-launcher-*')))
                self.assertFalse(runtime.recover(guard=nullcontext)['recovered'])
    def test_every_rollback_cut_can_abort_then_retry(self):
        for phase in ('prepared','exchanged','launcher_staged','launcher_replaced','validated'):
            with self.subTest(phase=phase):
                root=self.work/phase;shutil.copytree(self.root,root);runtime=store.RuntimeStore(root);self.install(runtime)
                current=runtime.inspect(physical=True)['identity']
                with self.assertRaises(Cut):runtime.rollback(guard=nullcontext,health=lambda *_:True,hook=self.cut(phase))
                runtime.recover(guard=nullcontext)
                self.assertEqual(runtime.inspect(physical=True)['identity'],current)
                self.assertEqual((root/store.SYSTEM_LAUNCHER).read_bytes(),store.SYSTEM_LF)
                runtime.rollback(guard=nullcontext,health=lambda *_:True)
                self.assertEqual(runtime.inspect(physical=True)['identity'],self.before)
    def test_committed_cut_stays_new_and_detects_later_external_tamper(self):
        with self.assertRaises(Cut):self.install(hook=self.cut('committed'))
        self.assertFalse(self.runtime.recover(guard=nullcontext)['recovered'])
        self.runtime.inspect(physical=True)
        (self.root/store.SYSTEM_LAUNCHER).write_bytes(store.SYSTEM_CRLF)
        with self.assertRaises(store.RuntimeStoreError):self.runtime.inspect()
    def test_other_historical_launcher_bytes_are_not_normalized(self):
        self.set_launcher(self.root,store.SYSTEM_LAUNCHER,store.SYSTEM_CRLF+b'#extra\r\n')
        with self.assertRaisesRegex(store.RuntimeStoreError,'byte-identical'):self.install()
        self.assertFalse(list(self.runtime.parent.glob('.dmr-runtime-*')))
    def test_application_launcher_change_is_not_normalized(self):
        self.set_launcher(self.root,'usr/local/sbin/dmr-app-update',self.app.replace(b'\n',b'\r\n'))
        try:
            with self.assertRaisesRegex(store.RuntimeStoreError,'byte-identical'):self.install()
        finally:self.set_launcher(self.root,'usr/local/sbin/dmr-app-update',self.app)
        self.assertFalse(list(self.runtime.parent.glob('.dmr-runtime-*')))
    def test_even_a_signed_non_eol_command_change_is_refused(self):
        factory=self.work/'different';shutil.copytree(self.factory,factory)
        self.set_launcher(factory,store.SYSTEM_LAUNCHER,store.SYSTEM_LF+b'#changed\n')
        package=self.work/'different.zip';bundle.build(factory,self.key,package,'0.1.2-dev.6',1,self.targets)
        with self.assertRaisesRegex(store.RuntimeStoreError,'byte-identical'):
            self.runtime.install(package,self.public,guard=nullcontext,health=lambda *_:True)
        self.assertFalse(list(self.runtime.parent.glob('.dmr-runtime-*')))
    def test_unknown_live_launcher_is_preserved_with_pending_job(self):
        with self.assertRaises(Cut):self.install(hook=self.cut('launcher_replaced'))
        bad=store.SYSTEM_LF+b'#foreign\n';(self.root/store.SYSTEM_LAUNCHER).write_bytes(bad)
        with self.assertRaises(store.RuntimeStoreError):self.runtime.recover(guard=nullcontext)
        self.assertEqual((self.root/store.SYSTEM_LAUNCHER).read_bytes(),bad);self.assertIsNotNone(self.runtime.state()['job'])
    def test_unknown_staged_file_is_not_removed(self):
        with self.assertRaises(Cut):self.install(hook=self.cut('launcher_staged'))
        temporary=next((self.root/'usr/local/sbin').glob('.dmr-launcher-*'));temporary.write_bytes(b'foreign')
        with self.assertRaises(store.RuntimeStoreError):self.runtime.recover(guard=nullcontext)
        self.assertEqual(temporary.read_bytes(),b'foreign');self.assertIsNotNone(self.runtime.state()['job'])
    def test_partial_known_staging_is_cleaned_during_recovery(self):
        with self.assertRaises(Cut):self.install(hook=self.cut('launcher_staged'))
        temporary=next((self.root/'usr/local/sbin').glob('.dmr-launcher-*'));temporary.write_bytes(store.SYSTEM_LF[:11]);temporary.chmod(0o600)
        self.runtime.recover(guard=nullcontext);self.assertFalse(temporary.exists())
        self.assertEqual(self.runtime.inspect(physical=True)['identity'],self.before)
    def test_real_process_sigkill_between_file_and_library_steps_recovers(self):
        code="""import os,signal,sys
from pathlib import Path
from contextlib import nullcontext
sys.path.insert(0,sys.argv[1])
from runtime_store import RuntimeStore
def hook(phase):
 if phase==sys.argv[5]:os.kill(os.getpid(),signal.SIGKILL)
RuntimeStore(sys.argv[2]).install(Path(sys.argv[3]),Path(sys.argv[4]),guard=nullcontext,health=lambda *_:True,hook=hook)
"""
        for phase in ('exchanged','launcher_staged','launcher_replaced'):
            with self.subTest(phase=phase):
                root=self.work/phase;shutil.copytree(self.root,root)
                r=subprocess.run(['/usr/bin/python3','-I','-B','-c',code,str(ROOT/'scripts'),str(root),str(self.package),str(self.public),phase],capture_output=True,timeout=30)
                self.assertEqual(r.returncode,-9,r.stderr)
                runtime=store.RuntimeStore(root);runtime.recover(guard=nullcontext)
                self.assertEqual(runtime.inspect(physical=True)['identity'],self.before);self.assertEqual(runtime.state()['floor'],1)
    def legacy_history(self):
        factory=self.work/'legacy-factory';shutil.copytree(self.factory,factory)
        self.set_launcher(factory,store.SYSTEM_LAUNCHER,store.SYSTEM_CRLF)
        first=self.work/'legacy-first.zip';bundle.build(factory,self.key,first,'0.1.2-test.1',1,self.targets)
        self.runtime.install(first,self.public,guard=nullcontext,health=lambda *_:True)
        second=self.work/'canonical-second.zip';bundle.build(self.factory,self.key,second,'0.1.2-test.2',2,self.targets)
        return second
    def test_all_earlier_snapshot_identities_survive_normalization(self):
        second=self.legacy_history()
        self.runtime.install(second,self.public,guard=nullcontext,health=lambda *_:True)
        state=self.runtime.state();self.assertEqual(len(state['snapshots']),2)
        for item in state['snapshots']:
            self.assertEqual(self.runtime.inspect(self.runtime.parent/item['slot'])['identity'],item['identity'])
        self.assertEqual((self.root/store.SYSTEM_LAUNCHER).read_bytes(),store.SYSTEM_LF)
    def test_aborted_normalization_preserves_previous_rollback(self):
        second=self.legacy_history()
        with self.assertRaises(Cut):
            self.runtime.install(second,self.public,guard=nullcontext,health=lambda *_:True,hook=self.cut('launcher_replaced'))
        self.runtime.recover(guard=nullcontext)
        self.runtime.rollback(guard=nullcontext,health=lambda *_:True)
        self.assertEqual(self.runtime.inspect(physical=True)['identity'],self.before)
        self.assertEqual(self.runtime.state()['floor'],2)
    def test_unknown_earlier_snapshot_blocks_before_external_mutation(self):
        second=self.legacy_history();state=self.runtime.state()
        backup=self.runtime.parent/state['snapshots'][0]['slot']
        (backup/'entry.py').write_bytes(b'unknown-historical-code')
        with self.assertRaises(store.RuntimeStoreError):
            self.runtime.install(second,self.public,guard=nullcontext,health=lambda *_:True)
        self.assertEqual((self.root/store.SYSTEM_LAUNCHER).read_bytes(),store.SYSTEM_CRLF)
        self.assertEqual(self.runtime.state()['floor'],1)
        self.assertEqual((backup/'entry.py').read_bytes(),b'unknown-historical-code')

    def test_non_boolean_or_legacy_flag_cannot_enable_partial_view(self):
        with self.assertRaises(Cut):self.install(hook=self.cut('exchanged'))
        state=self.runtime.state()
        for schema,flag in ((1,True),(2,1),(2,False)):
            with self.subTest(schema=schema,flag=flag):
                v=json.loads(json.dumps(state));v['schema']=schema;v['job'][store.EOL_FLAG]=flag;self.runtime.save(v)
                with self.assertRaises(store.RuntimeStoreError):self.runtime.inspect()
        self.runtime.save(state);self.runtime.recover(guard=nullcontext)
