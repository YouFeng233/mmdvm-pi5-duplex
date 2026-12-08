import importlib.util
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
