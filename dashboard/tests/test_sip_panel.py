import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from dmr_dashboard.sip_panel import line_status, presets


class SipPanelTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.line = self.root / "run/dmr-sip-line"
        self.line.mkdir(parents=True)
        self.info = ("LoadState=loaded\nActiveState=active\nMainPID=99\nUnitFileState=enabled\n"
                     "ActiveEnterTimestampMonotonic=1000000\n")

    def query(self, info):
        result = subprocess.CompletedProcess([], 0, info)
        with patch("dmr_dashboard.sip_panel.subprocess.run", return_value=result):
            return line_status(self.root)

    def test_active_is_not_registered(self):
        self.assertEqual(self.query(self.info)["state"], "unknown")
        (self.line/"state").write_text("standby\n")
        (self.line/"renewals").write_text("3\n")
        (self.line/"code").write_text("private-pin")
        data = self.query(self.info)
        self.assertEqual(data["state"], "standby")
        self.assertTrue(data["autostart"])
        self.assertEqual(data["renewals"], 3)
        self.assertNotIn("private-pin", json.dumps(data))
        self.assertEqual(self.query(self.info.replace("=active","=failed"))["state"], "stopped")
        self.assertEqual(self.query("LoadState=not-found\n")["state"], "absent")
        (self.line/"state").write_text("unexpected")
        self.assertEqual(self.query(self.info)["state"], "unknown")

    def test_private_presets_reject_links(self):
        path = self.root / "sip-presets-v1.json"
        presets(self.root, {"id":"16000001", "number":"0491570006"})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        (self.line/"state").symlink_to(path)
        self.assertEqual(self.query(self.info)["state"], "unknown")
        path.rename(self.root/"old")
        path.symlink_to(self.root/"old")
        with self.assertRaises(OSError):
            presets(self.root)
