"""Real signed bundles and filesystem crash recovery in temporary roots only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard import update_bundle as bundle
from dmr_dashboard import config_snapshot
from dmr_dashboard.app_transaction import ApplicationTransaction, TransactionError

class PowerLoss(BaseException):
    pass

@unittest.skipUnless(os.name == 'posix' and Path('/usr/bin/openssl').is_file(), 'Linux filesystem transactions')
class ApplicationTransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys=tempfile.TemporaryDirectory();root=Path(cls.keys.name)
        cls.private=root/'release.pem';cls.public=root/'release.der'
        subprocess.run(['/usr/bin/openssl','genpkey','-algorithm','ED25519','-out',str(cls.private)],check=True,capture_output=True)
        cls.private.chmod(0o600)
        subprocess.run(['/usr/bin/openssl','pkey','-in',str(cls.private),'-pubout','-outform','DER','-out',str(cls.public)],check=True,capture_output=True)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.config=self.root/'etc/mmdvm-dmr';self.config.mkdir(parents=True)
        self.settings=self.config/'settings.json';self.settings.write_text('{"password":"SYNTHETIC-PRIVATE"}')
        (self.root/'etc/dmr-headless-image').touch()
        from update_fixture import pi5
        pi5(self.root)
        trust=self.root/'etc/dmr-updates';trust.mkdir()
        (trust/'release-ed25519.der').write_bytes(self.public.read_bytes())
        (trust/'bootstrap.json').write_text(json.dumps({'schema':1,'product':bundle.PRODUCT,'key_id':hashlib.sha256(self.public.read_bytes()).hexdigest(),'minimum_sequence':10}))
        self.tx=ApplicationTransaction(self.root,lambda:True)
        self.tx.target.mkdir(parents=True);(self.tx.target/'old.py').write_text('BASELINE = True\n')
        source=self.root/'source/dmr_dashboard';source.mkdir(parents=True)
        (source/'__init__.py').write_text('__version__ = "0.1.0-test"\n')
        (source/'server.py').write_text('SERVER = True\n');(source/'control.py').write_text('CONTROL = True\n')
        self.source=source;self.package=self.root/'bundle.zip'
        bundle.build_bundle(source,self.private,self.package,'0.1.0-test',18)
        self.stage=bundle.stage_bundle(self.package,self.root)['staged_id']
        self.snapshot=config_snapshot.create_snapshot(self.root)['snapshot_id']
        self.before=self.settings.read_bytes()
    def tearDown(self):self.temp.cleanup()
    def prepare(self):return self.tx.prepare(self.stage,self.snapshot)['transaction_id']
    def preserved(self):self.assertEqual(self.settings.read_bytes(),self.before)
    def old(self):self.assertTrue((self.tx.target/'old.py').is_file());self.preserved()
    def test_healthy_commit_retains_configuration_and_previous_program(self):
        identifier=self.prepare();self.tx.activate(identifier)
        self.tx.commit(identifier,lambda version:version=='0.1.0-test')
        self.assertFalse(self.tx.pending.exists());self.preserved()
        self.assertTrue((self.tx.parent/('.previous-'+identifier)/'old.py').is_file())
        self.assertEqual(json.loads((self.tx.base/'state.json').read_text())['highest_sequence'],18)
        with self.assertRaises(ValueError):bundle.stage_bundle(self.package,self.root)
    def test_health_failure_can_restore_previous_program(self):
        identifier=self.prepare();self.tx.activate(identifier)
        with self.assertRaises(TransactionError):self.tx.commit(identifier,lambda version:False)
        self.tx.rollback(identifier);self.old();self.assertFalse((self.tx.base/'state.json').exists())
    def crash_rename(self,second):
        identifier=self.prepare();original=Path.rename
        target=self.tx.target;candidate=self.tx.parent/('.candidate-'+identifier)
        def rename(path,destination):
            result=original(path,destination)
            if path==(candidate if second else target):raise PowerLoss()
            return result
        with patch.object(Path,'rename',rename):
            with self.assertRaises(PowerLoss):self.tx.activate(identifier)
        ApplicationTransaction(self.root,lambda:True).recover();self.old()
        self.assertFalse(self.tx.pending.exists())
    def test_crash_after_old_program_rename(self):self.crash_rename(False)
    def test_crash_after_new_program_rename(self):self.crash_rename(True)
    def test_counter_durability_before_commit_journal(self):
        identifier=self.prepare();self.tx.activate(identifier);save=self.tx._save_record
        def fail(record):
            if record['phase']=='committed':raise PowerLoss()
            return save(record)
        with patch.object(self.tx,'_save_record',fail):
            with self.assertRaises(PowerLoss):self.tx.commit(identifier,lambda version:True)
        self.tx.recover();self.old()
        self.assertEqual(json.loads((self.tx.base/'state.json').read_text())['highest_sequence'],18)
        with self.assertRaises(ValueError):bundle.stage_bundle(self.package,self.root)
    def test_committed_journal_recovery_keeps_new_program(self):
        identifier=self.prepare();self.tx.activate(identifier)
        with patch.object(self.tx,'_clear_pending',side_effect=PowerLoss()):
            with self.assertRaises(PowerLoss):self.tx.commit(identifier,lambda version:True)
        self.assertTrue(self.tx.recover()['kept_committed_program'])
        self.assertTrue((self.tx.target/'server.py').exists());self.preserved()
    def test_service_guard_and_pending_guard(self):
        with self.assertRaises(TransactionError):ApplicationTransaction(self.root,lambda:False).prepare(self.stage,self.snapshot)
        identifier=self.prepare()
        with self.assertRaises(TransactionError):self.prepare()
        self.tx.rollback(identifier);self.old()
    def test_candidate_tampering_refused_before_swap(self):
        identifier=self.prepare();candidate=self.tx.parent/('.candidate-'+identifier)
        (candidate/'server.py').write_text('CHANGED = True')
        with self.assertRaises(TransactionError):self.tx.activate(identifier)
        self.old();self.tx.rollback(identifier)
    def test_archive_tampering_refused(self):
        archive=self.tx.base/'staging'/self.stage/'.archive.zip'
        archive.write_bytes(b'INVALID')
        with self.assertRaises(ValueError):self.prepare()
        self.old()
    def test_snapshot_permissions_and_identifier_refused(self):
        archive=self.root/'var/backups/dmr-updates'/self.snapshot/'snapshot.tar.gz';archive.chmod(0o644)
        with self.assertRaises(TransactionError):self.prepare()
        with self.assertRaises(TransactionError):self.tx.prepare('../escape',self.snapshot)
        self.old()
    def test_invalid_syntax_never_activates(self):
        (self.source/'server.py').write_text('def broken(:')
        package=self.root/'broken.zip';bundle.build_bundle(self.source,self.private,package,'0.1.0-test',19)
        stage=bundle.stage_bundle(package,self.root)['staged_id']
        with self.assertRaises(TransactionError):self.tx.prepare(stage,self.snapshot)
        self.assertFalse(self.tx.pending.exists());self.old()
    def test_unexpected_target_blocks_recovery_without_deletion(self):
        identifier=self.prepare();self.tx.activate(identifier)
        (self.tx.target/'.dmr-update-id').unlink()
        with self.assertRaises(TransactionError):self.tx.recover()
        self.assertTrue((self.tx.target/'server.py').exists());self.assertTrue(self.tx.pending.exists())
