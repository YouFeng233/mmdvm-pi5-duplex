import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from dmr_dashboard.sip_panel import line_status, presets
from dmr_dashboard.sip_plan import fingerprint


class SipPanelTest(unittest.TestCase):
    def test_pickup_diagnostics_only_while_ringing(self):
        from dmr_dashboard.sip_panel import recent_trial_events
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"events"
            rows = [dict(slot=2, event="ptt", mode=mode, offered=active, state=state)
                    for mode, active, state in (
                        ("other-group", True, "ringing"), ("reply", False, "ringing"),
                        ("alert-group", False, "ringing"), ("reply", False, "connected"),
                        ("other-group", False, "idle"), ("reply", None, "ringing"))]
            path.write_text(json.dumps(dict(version=1, events=rows)))
            self.assertEqual([row["event"] for row in reversed(recent_trial_events(path))],
                             ["wrong-group", "outside-window", "outside-window",
                              "reply", "other-group", "reply"])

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

    def test_current_linked_reports_required(self):
        from dmr_dashboard.sip_panel import bridge_status
        guard = self.root/"run/dmr-route-guard"
        guard.mkdir()
        policy = self.root/"sip-policy"
        def read(state="armed",route="paired"):
            with patch("dmr_dashboard.sip_panel.time.monotonic_ns",return_value=12000000000):
                return bridge_status(self.line,guard,policy,state,route)
        self.assertEqual(read()["mode"],"off")
        policy.write_text("trial-v1\n")
        self.assertIsNone(read()["active"])
        base = dict(plan=fingerprint(),ms=11000,mode="trial-v1",tag="f"*64,linked=True,until=20000)
        line = self.line/"voice.json"
        radio = guard/"voice.json"
        line.write_text(json.dumps(dict(base,state="armed")))
        radio.write_text(json.dumps(dict(base,peers=True)))
        report = guard/"trial.json"
        report.write_text(json.dumps(dict(version=1,events=[
            dict(slot=1,event="ptt",mode="other-group",offered=True,after_ms=555,caller="private-id"),
            dict(slot=2,event="ptt",mode="reply",offered=False,after_ms=90),
            dict(slot=1,event="reply-collision",source="private-id"),
            dict(slot=2,event="reply-timeout"),dict(slot=1,event="reply-invalid"),
            dict(slot=2,event="reply-too-long"),
            dict(slot=1,event="private-id"),dict(slot=True,event="connected")])))
        result = read()
        self.assertTrue(result["active"])
        self.assertFalse(result["outbound"])
        self.assertEqual(result["remaining"],8)
        self.assertEqual(result["events"],[dict(slot=2,event="reply-too-long",delay=None),
                                            dict(slot=1,event="reply-invalid",delay=None),
                                            dict(slot=2,event="reply-timeout",delay=None),
                                            dict(slot=1,event="reply-collision",delay=None),
                                            dict(slot=2,event="reply",delay=None),
                                            dict(slot=1,event="other-group",delay=555)])
        for key in ("private-id","f"*64):
            self.assertNotIn(key,json.dumps(result))
        self.assertIsNone(read("offline")["active"])
        self.assertIsNone(read(route="direct")["active"])
        for change in (dict(plan="0"*64),dict(ms=7999),dict(ms=12001),dict(until=12000),dict(linked=False),
                       dict(tag="e"*64),dict(peers=False),dict(mode="presets-v1")):
            radio.write_text(json.dumps({**base,"peers":True,**change}))
            self.assertIsNone(read()["active"])
        policy.unlink()
        self.assertIsNone(read()["active"])

    def test_outbound_requires_both_running_services(self):
        from dmr_dashboard.sip_panel import bridge_status
        guard = self.root/"run/dmr-route-guard"
        guard.mkdir()
        policy = self.root/"sip-policy"
        for mode in ("inbound-v1","presets-v1"):
            policy.write_text(mode)
            for state in ("armed","standby"):
                current = dict(plan=fingerprint(),ms=3000,mode=mode,tag="1"*64,linked=True,until=0)
                (self.line/"voice.json").write_text(json.dumps(dict(current,state=state)))
                (guard/"voice.json").write_text(json.dumps(dict(current,peers=True)))
                with patch("dmr_dashboard.sip_panel.time.monotonic_ns",return_value=4000000000):
                    result = bridge_status(self.line,guard,policy,state,"paired")
                self.assertEqual(result["active"],state=="armed")
                self.assertEqual(result["outbound"],state=="armed" and mode=="presets-v1")
                self.assertFalse(result["events"])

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
