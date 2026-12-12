"""Verify fresh offline image SIP units without running them."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("factory", ROOT/"labs/sip/install_standby.py")
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)


class Factory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.units = self.root/"etc/systemd/system"
        self.units.mkdir(parents=True)
        (self.root/"etc/dmr-image.json").write_text("{}")
        (self.root/"etc/mmdvm-dmr").mkdir()

    def test_clean_and_disabled(self):
        factory.install(self.root)
        key = self.units/"dmr-control.service.wants/dmr-sip-key.service"
        self.assertEqual(key.resolve(strict=True),self.units/"dmr-sip-key.service")
        self.assertIn("systemd-creds setup",key.read_text())
        self.assertTrue((self.units/"dmr-sip-switch.service").is_file())
        self.assertFalse(any((self.root/"etc/credstore.encrypted").iterdir()))
        self.assertFalse(any((self.root/"etc/mmdvm-dmr").iterdir()))
        self.assertFalse((self.root/"var/lib/systemd/credential.secret").exists())
        self.assertFalse((self.units/"dmr-route-guard.service").exists())
        preset = self.root/"etc/systemd/system-preset/00-dmr-defaults.preset"
        preset.parent.mkdir()
        shutil.copyfile(ROOT/"deploy/systemd"/preset.name,preset)
        self.assertIn("disable dmr-sip-line.service",preset.read_text().splitlines())
        if shutil.which("systemctl"):
            subprocess.run(["systemctl","--root="+str(self.root),"preset","dmr-sip-line.service"],check=True)
        self.assertFalse(list(self.units.glob("*.wants/dmr-sip-line.service")))

    def test_boot_lock_is_configured_without_baking_in_runtime_state(self):
        factory.install(self.root)
        rule = self.root/"etc/tmpfiles.d/dmr-sip-lock.conf"
        self.assertEqual(rule.read_bytes(),(ROOT/"labs/sip/linked-lock.tmpfiles").read_bytes())
        self.assertIn("f /run/lock/dmr-updates.lock 0600 root root - -",rule.read_text().splitlines())
        self.assertFalse((self.root/"run/lock/dmr-updates.lock").exists())

    def test_existing_lock_rule_is_preserved(self):
        rule = self.root/"etc/tmpfiles.d/dmr-sip-lock.conf"
        rule.parent.mkdir()
        rule.write_text("existing")
        with self.assertRaises(ValueError):
            factory.install(self.root)
        self.assertEqual(rule.read_text(),"existing")
        self.assertFalse(any(self.units.iterdir()))

    def test_refuse_provisioned_tree(self):
        for name in ("etc/mmdvm-dmr/sip-profile.json","var/lib/systemd/credential.secret",
                     "etc/credstore.encrypted/dmr-sip-line"):
            path = self.root/name
            path.parent.mkdir(exist_ok=True,parents=True)
            path.touch()
            with self.assertRaises(ValueError):
                factory.install(self.root)
            path.unlink()
        self.assertFalse(any(self.units.iterdir()))
        with self.assertRaises(ValueError):
            factory.install(Path("/"))
