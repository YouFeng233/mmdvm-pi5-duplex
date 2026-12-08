"""Cross-process updater exclusion without touching production configuration."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard.control import Controller
from dmr_dashboard.remote import RemoteConfig
from dmr_dashboard.maintenance import configuration_lock, configuration_write

@unittest.skipUnless(os.name=='posix','Linux maintenance locks')
class UpdateWriteGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.config=self.root/'etc/mmdvm-dmr';self.controller=Controller(self.config)
        self.pending=self.root/'var/lib/dmr-updates/pending.json'
    def tearDown(self):self.temp.cleanup()
    def suspend(self):
        self.pending.parent.mkdir(parents=True);self.pending.write_text('INTERRUPTED TRANSACTION')
    def child(self,body):
        code='from pathlib import Path\nfrom dmr_dashboard.control import Controller\nfrom dmr_dashboard.remote import RemoteConfig\nroot=Path('+repr(str(self.root))+')\n'+body
        return subprocess.run([sys.executable,'-B','-c',code],env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[1])},capture_output=True,text=True,timeout=5)
    def test_update_lock_blocks_controller_writes_across_processes(self):
        with configuration_lock(self.root/'run/lock/dmr-updates.lock'):
            result=self.child("try:\n Controller(root/'etc/mmdvm-dmr').execute({'operation':'apply','settings':{}})\nexcept OSError: raise SystemExit(7)\n")
        self.assertEqual(result.returncode,7,result.stderr)
        self.assertFalse((self.config/'settings.json').exists())
    def test_update_lock_allows_readonly_capability_across_processes(self):
        with configuration_lock(self.root/'run/lock/dmr-updates.lock'):
            result=self.child("assert Controller(root/'etc/mmdvm-dmr').execute({'operation':'maintenance_capabilities'})['update_write_guard_schema']==1\n")
        self.assertEqual(result.returncode,0,result.stderr)
    def test_pending_journal_blocks_controller_mutations_and_allows_reads(self):
        self.suspend()
        for operation in ('apply','privacy_apply','wifi_enable','wifi_apply','wifi_scan','ids_update'):
            with self.subTest(operation=operation),self.assertRaises(OSError):self.controller.execute({'operation':operation,'settings':{}})
        self.assertEqual(self.controller.execute({'operation':'maintenance_capabilities'})['configuration_lock_schema'],1)
        self.assertIn('ui_language',self.controller.execute({'operation':'public_preferences'}))
        self.assertEqual(self.pending.read_text(),'INTERRUPTED TRANSACTION')
    def test_service_job_blocks_writes_before_application_transaction_exists(self):
        job=self.root/'var/lib/dmr-updates/job.json';job.parent.mkdir(parents=True)
        job.write_text('STOPPING APPLICATION SERVICES')
        with self.assertRaises(OSError):self.controller.execute({'operation':'apply','settings':{}})
        self.assertTrue(self.controller.execute({'operation':'maintenance_capabilities'})['ok'])

    def test_dangling_pending_journal_also_blocks_writes(self):
        self.pending.parent.mkdir(parents=True);self.pending.symlink_to(self.root/'missing')
        with self.assertRaises(OSError):self.controller.execute({'operation':'apply','settings':{}})
    def test_remote_writes_block_before_commands_or_token_files(self):
        self.suspend();remote=RemoteConfig(self.root)
        with patch.object(remote,'run',side_effect=AssertionError('No commands allowed')):
            for invoke in (lambda:remote.set_origins(add=['https://example.net']),lambda:remote.cloudflare('SYNTHETIC-TOKEN'),lambda:remote.tailscale_serve()):
                with self.assertRaises(OSError):invoke()
        self.assertFalse((self.root/'etc/cloudflared').exists())
    def test_remote_lock_order_avoids_waiting_on_remote_while_updating(self):
        # An updater can hold update before it needs remote/config; the writer
        # must fail on update first, rather than acquiring remote and deadlocking.
        with configuration_lock(self.root/'run/lock/dmr-updates.lock'):
            result=self.child("try:\n remote=RemoteConfig(root); remote.run=lambda *a,**kw: None; remote.set_origins(add=['https://example.net'])\nexcept OSError: raise SystemExit(7)\n")
            with configuration_lock(self.root/'run/lock/dmr-remote.lock',timeout=0.2):pass
        self.assertEqual(result.returncode,7,result.stderr)
    def test_write_locks_are_reentrant_and_released_on_failure(self):
        with self.assertRaises(RuntimeError):
            with configuration_write(self.root):
                with configuration_write(self.root):raise RuntimeError('SYNTHETIC')
        result=self.child("remote=RemoteConfig(root); remote.run=lambda *a,**kw: None; remote.set_origins(add=['https://example.net'])\n")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('https://example.net',(self.root/'etc/dmr-dashboard/environment').read_text())
