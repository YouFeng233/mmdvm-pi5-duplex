import importlib.util
import hashlib
import shutil
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('update_plan', PROJECT/'scripts/plan-device-update.py')
update = importlib.util.module_from_spec(spec); spec.loader.exec_module(update)

class UpdatePlanTests(unittest.TestCase):
    def fixture(self, root):
        (root/'etc').mkdir()
        (root/'etc/dmr-headless-image').touch()
        (root/'etc/dmr-image.json').write_text(json.dumps({'revision':'test-image'}))
        app=root/'opt/dmr-dashboard/dmr_dashboard';app.mkdir(parents=True)
        (app/'__init__.py').write_text('__version__ = "test-app"')
        config=root/'etc/mmdvm-dmr';config.mkdir()
        (config/'settings.json').write_text('{"hotspot_password":"private-test-only"}')
        return config

    def test_no_changes_or_secret_contents_in_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);self.fixture(root)
            before={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
            with patch.object(update.subprocess,'run',side_effect=AssertionError('Unexpected subprocess')):
                report=update.plan(root,architecture='aarch64')
            self.assertFalse(report['update_applied'])
            self.assertFalse(report['application_update']['implemented'])
            self.assertNotIn('private-test-only',json.dumps(report))
            self.assertEqual(before,{str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()})
            self.assertIn('/var/lib/mmdvm-dmr/privacy',report['nonrollback_state'])

    def runtime(self, root):
        from dmr_dashboard.update_admin import RUNTIME
        files={}
        for name in RUNTIME:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(b'# synthetic runtime file, never executed\n');p.chmod(0o755 if name in ('usr/local/sbin/dmr-app-update','usr/local/sbin/dmr-system-update') else 0o644)
            files[name]=hashlib.sha256(p.read_bytes()).hexdigest()
        marker=root/'usr/lib/dmr-updater/runtime.json'
        marker.write_text(json.dumps({'schema':1,'application_self_update':False,'files_sha256':files}));marker.chmod(0o644)
        trust=root/'etc/dmr-updates';trust.mkdir()
        for p in (PROJECT/'deploy/update-trust').iterdir():
            shutil.copyfile(p,trust/p.name);(trust/p.name).chmod(0o644)
        return marker

    def test_verified_runtime_is_reported_without_commands_or_service_readiness_claim(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);self.fixture(root);self.runtime(root)
            before={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
            with patch.object(update.subprocess,'run',side_effect=AssertionError('Unexpected subprocess')):
                report=update.plan(root,architecture='aarch64')['application_update']
            self.assertTrue(report['implemented']);self.assertTrue(report['runtime_ready'])
            self.assertTrue(report['trust_ready']);self.assertTrue(report['channel_ready'])
            self.assertFalse(report['service_readiness_checked']);self.assertIsNone(report['can_install'])
            self.assertEqual(report['status_page'],'/settings/updates')
            self.assertEqual(before,{str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()})
            self.assertNotIn('index_url',json.dumps(report))

    def test_tampered_or_linked_runtime_is_not_reported_ready(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);self.fixture(root);marker=self.runtime(root)
            p=root/'usr/lib/dmr-updater/entry.py';p.write_bytes(b'tampered')
            with patch.object(update.subprocess,'run',side_effect=AssertionError('Unexpected subprocess')):
                report=update.plan(root)['application_update']
            self.assertFalse(report['runtime_ready']);self.assertIsNone(report['implemented'])
            marker.unlink();marker.symlink_to(root/'etc/dmr-image.json')
            self.assertFalse(update.plan(root)['application_update']['runtime_ready'])

    def test_missing_trust_does_not_hide_valid_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);self.fixture(root);self.runtime(root)
            (root/'etc/dmr-updates/bootstrap.json').unlink()
            report=update.plan(root)['application_update']
            self.assertTrue(report['implemented']);self.assertFalse(report['trust_ready']);self.assertFalse(report['channel_ready'])

    def test_unrecognized_image_and_fixture_apt_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with self.assertRaises(ValueError):update.plan(root)
            self.fixture(root)
            with patch.object(update.subprocess,'run',side_effect=AssertionError('Unexpected subprocess')):
                with self.assertRaises(ValueError):update.plan(root,simulate_packages=True)

    def test_pending_transaction_and_wrong_architecture_block_updates(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);config=self.fixture(root)
            (config/'.RFPrivacy.pending').touch()
            report=update.plan(root,architecture='x86_64')
            self.assertEqual(set(report['blockers']),{'arm64_required','privacy_transaction_needs_recovery'})

    @unittest.skipUnless(os.name=='posix','Linux shell boundary')
    def test_factory_upgrader_refuses_without_build_context_before_commands(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);marker=root/'called';probe=root/'dpkg'
            probe.write_text('#!/bin/sh\ntouch "'+str(marker)+'"\n');probe.chmod(0o755)
            env={**os.environ,'PATH':str(root)+':'+os.environ['PATH']};env.pop('DMR_IMAGE_BUILD',None)
            result=subprocess.run(['/bin/sh',str(PROJECT/'scripts/upgrade-rootfs.sh')],env=env,capture_output=True,text=True,timeout=5)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('not a live updater',result.stderr)
            self.assertFalse(marker.exists())
