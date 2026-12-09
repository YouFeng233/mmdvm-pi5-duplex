from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from dmr_dashboard import config_snapshot as snapshot
from dmr_dashboard.maintenance import configuration_lock
from dmr_dashboard.control import Controller
from dmr_dashboard.remote import RemoteConfig

@unittest.skipUnless(os.name == 'posix', 'Linux private maintenance snapshots')
class ConfigSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = self.root/'etc/mmdvm-dmr'
        self.config.mkdir(parents=True);self.config.chmod(0o750)
        (self.root/'etc/dmr-headless-image').touch()
        from update_fixture import pi5
        pi5(self.root)
        self.settings = self.config/'settings.json'
        self.settings.write_text('{"hotspot_password":"TEST-PRIVATE-PASSWORD"}')
        self.settings.chmod(0o600)
        self.base = self.root/'var/backups/dmr-updates'
    def tearDown(self):
        self.temp.cleanup()
    def archive(self, result):
        return self.base/result['snapshot_id']/'snapshot.tar.gz'
    def no_partial(self):
        self.assertFalse(self.base.exists() and list(self.base.iterdir()))

    def test_private_snapshot_captures_wal_and_preserves_file_and_directory_permissions(self):
        directory = self.root/'var/lib/dmr-dashboard';directory.mkdir(parents=True)
        db = sqlite3.connect(directory/'auth.sqlite')
        try:
            db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA wal_autocheckpoint=0')
            db.execute('CREATE TABLE accounts (value TEXT)')
            db.execute('INSERT INTO accounts VALUES (?)',('baseline',));db.commit()
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            db.execute('INSERT INTO accounts VALUES (?)',('WAL-ONLY-ACCOUNT',));db.commit()
            self.assertGreater((directory/'auth.sqlite-wal').stat().st_size,0)
            key=self.config/'RFPrivacy.key';key.write_bytes(b'PRIVATE-TEST-KEY');key.chmod(0o600)
            counter=self.root/'var/lib/mmdvm-dmr/privacy/counter';counter.parent.mkdir(parents=True)
            counter.write_bytes(b'NEVER-ROLLBACK-STATE')
            result=snapshot.create_snapshot(self.root)
            self.assertNotIn('TEST-PRIVATE-PASSWORD',json.dumps(result))
            self.assertNotIn('PRIVATE-TEST-KEY',json.dumps(result))
            self.assertEqual(result['sqlite_databases'],1)
            self.assertFalse(result['restore_implemented'])
            archive=self.archive(result)
            self.assertEqual(archive.stat().st_mode&0o777,0o600)
            self.assertEqual(archive.parent.stat().st_mode&0o777,0o700)
            with tarfile.open(archive) as tar:
                self.assertTrue(all(m.isfile() or m.isdir() for m in tar.getmembers()))
                self.assertFalse(any(n.endswith(('-wal','-shm')) for n in tar.getnames()))
                self.assertFalse(any('mmdvm-dmr/privacy' in n for n in tar.getnames()))
                self.assertEqual(tar.getmember('payload/etc/mmdvm-dmr').mode,0o750)
                self.assertEqual(tar.getmember('payload/etc/mmdvm-dmr/settings.json').mode,0o600)
                self.assertEqual(tar.extractfile('payload/etc/mmdvm-dmr/settings.json').read(),self.settings.read_bytes())
                restored=self.root/'restored.sqlite'
                restored.write_bytes(tar.extractfile('payload/var/lib/dmr-dashboard/auth.sqlite').read())
                with closing(sqlite3.connect(restored)) as copy:
                    self.assertEqual(copy.execute('SELECT value FROM accounts ORDER BY rowid').fetchall(),[('baseline',),('WAL-ONLY-ACCOUNT',)])
                manifest=json.load(tar.extractfile('manifest.json'))
                self.assertEqual(manifest['never_rollback'],['var/lib/mmdvm-dmr/privacy'])
                self.assertFalse(manifest['cross_device_restore_supported'])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM accounts').fetchone()[0],2)
            self.assertEqual(counter.read_bytes(),b'NEVER-ROLLBACK-STATE')
        finally:
            db.close()

    def test_pending_transaction_and_dangling_pending_link_are_refused(self):
        pending=self.config/'.RFPrivacy.pending'
        pending.touch()
        with self.assertRaises(ValueError):snapshot.create_snapshot(self.root)
        pending.unlink();pending.symlink_to(self.root/'absent')
        with self.assertRaises(ValueError):snapshot.create_snapshot(self.root)
        self.no_partial()

    def test_source_symlink_and_fifo_never_enter_an_archive(self):
        hostile=self.config/'Host.ini'
        hostile.symlink_to(self.settings)
        with self.assertRaises(ValueError):snapshot.create_snapshot(self.root)
        hostile.unlink();os.mkfifo(hostile)
        started=time.monotonic()
        with self.assertRaises(ValueError):snapshot.create_snapshot(self.root)
        self.assertLess(time.monotonic()-started,2)
        self.no_partial()

    def test_size_limit_cleans_the_private_partial_snapshot(self):
        with patch.object(snapshot,'MAX_FILE',2):
            with self.assertRaises(ValueError):snapshot.create_snapshot(self.root)
        self.no_partial()
        self.assertIn('TEST-PRIVATE-PASSWORD',self.settings.read_text())

    def test_entry_count_limit_refuses_before_creating_an_archive(self):
        with patch.object(snapshot,'MAX_ENTRIES',1):
            with self.assertRaises(ValueError):snapshot.create_snapshot(self.root)
        self.no_partial()

    def test_configuration_change_during_copy_aborts_without_undoing_external_write(self):
        original=snapshot._regular_bytes;changed=False
        def read(path):
            nonlocal changed
            result=original(path)
            if path==self.settings and not changed:
                changed=True;path.write_text('external-config-change')
            return result
        with patch.object(snapshot,'_regular_bytes',side_effect=read):
            with self.assertRaises(ValueError):snapshot.create_snapshot(self.root)
        self.no_partial()
        self.assertEqual(self.settings.read_text(),'external-config-change')

    def test_corrupt_database_is_not_published_as_a_complete_snapshot(self):
        directory=self.root/'var/lib/dmr-dashboard';directory.mkdir(parents=True)
        (directory/'auth.sqlite').write_bytes(b'not a SQLite database')
        with self.assertRaises(sqlite3.Error):snapshot.create_snapshot(self.root)
        self.no_partial()

    def test_snapshot_waits_for_a_configuration_transaction(self):
        results=[];errors=[];started=threading.Event()
        def backup():
            started.set()
            try:results.append(snapshot.create_snapshot(self.root))
            except Exception as error:errors.append(error)
        with configuration_lock(self.root/'run/lock/dmr-config.lock'):
            thread=threading.Thread(target=backup);thread.start();self.assertTrue(started.wait(1))
            time.sleep(0.05);self.assertFalse(results)
            self.settings.write_text('complete-new-configuration')
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive());self.assertFalse(errors)
        with tarfile.open(self.archive(results[0])) as tar:
            self.assertEqual(tar.extractfile('payload/etc/mmdvm-dmr/settings.json').read(),b'complete-new-configuration')

    def test_lock_is_enforced_between_processes_and_reentrant_in_one_process(self):
        lock=self.root/'run/lock/shared.lock'
        script="from pathlib import Path\nfrom dmr_dashboard.maintenance import configuration_lock\ntry:\n with configuration_lock(Path("+repr(str(lock))+"),timeout=0.1): pass\nexcept OSError: raise SystemExit(7)\n"
        environment={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[1])}
        with configuration_lock(lock):
            with configuration_lock(lock):
                result=subprocess.run([sys.executable,'-B','-c',script],env=environment,timeout=5,capture_output=True,text=True)
                self.assertEqual(result.returncode,7,result.stderr)
        with configuration_lock(lock):pass
        lock.chmod(0o666)
        with self.assertRaises(OSError):
            with configuration_lock(lock):pass
        lock.unlink()
        target=self.root/'unrelated-file';target.write_bytes(b'unchanged')
        lock.symlink_to(target)
        with self.assertRaises(OSError):
            with configuration_lock(lock):pass
        self.assertEqual(target.read_bytes(),b'unchanged')

    def test_controller_capability_and_nested_remote_operations_use_same_lock(self):
        lock=self.root/'run/lock/dmr-config.lock'
        with patch('dmr_dashboard.maintenance.CONFIG_LOCK',lock):
            controller=Controller(self.config)
            self.assertEqual(controller.execute({'operation':'maintenance_capabilities'})['configuration_lock_schema'],1)
            remote=RemoteConfig(self.root)
            with patch.object(remote,'run',side_effect=lambda args,**kw:json.dumps({'Self':{'DNSName':'test.example.ts.net'}}) if 'status' in args else ''):
                result=remote.tailscale_serve()
            self.assertEqual(result['origins'],['https://test.example.ts.net'])

    def test_production_snapshot_refuses_an_old_controller_before_lock_or_copy(self):
        with patch.object(Path,'is_file',return_value=True), patch('dmr_dashboard.control.request',return_value={'ok':False}), patch.object(snapshot,'configuration_lock',side_effect=AssertionError('Should not lock or write')):
            with self.assertRaises(ValueError):snapshot.create_snapshot(Path('/'))
