# SPDX-License-Identifier: GPL-2.0-or-later
"""Fault injection at on-disk commit boundaries. No service or device access."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from dmr_dashboard.settings import render, validate
from dmr_dashboard.sip_route import MARKER, enabled
from route_switch import FLAG, GUARD, HOST_UNIT, GATEWAY_UNIT, Plan, pair, replace


class PowerLoss(BaseException):
    pass


class SwitchTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.gid = os.getegid()
        self.cfg = validate(dict(callsign="TEST1",dmr_id=1000999))
        replace(self.root/"settings.json",json.dumps(self.cfg).encode())
        replace(self.root/"configured",b"configured\n")
        for name,value in render(self.cfg).items():
            replace(self.root/name,value.encode(),self.gid)
        self.s = Mock()
        self.live = {HOST_UNIT:41,GATEWAY_UNIT:42,GUARD:0}
        self.s.pid.side_effect = self.live.__getitem__
        self.s.call.side_effect = self.manage
        self.plan = Plan(self.root,self.gid)
        for key in ("owns","ready"):
            p = patch("route_switch."+key,return_value=True)
            self.addCleanup(p.stop)
            setattr(self,key,p.start())

    def manage(self, action, name):
        self.assertIn(name, (GUARD,HOST_UNIT))
        self.assertIn(action, ("start","stop"))
        self.live[name] = 0 if action == "stop" else 66

    def apply(self):
        return pair(self.root,self.gid,self.s)

    def test_unexpected_inputs_do_not_stop_host(self):
        files = {"Gateway.ini":b"RptPort=99\n","Host.ini":b"LocalPort=99\n",
                 "settings.json":b"INVALID", "configured":b"", FLAG:b"wrong\n",
                 "Privacy.json":b"{}", ".RFPrivacy.pending":b"pending", "sip-policy":b"inbound-v1\n"}
        for name,extra in files.items():
            with self.subTest(name=name):
                path = self.root/name
                previous = path.read_bytes() if path.exists() else b""
                gid = self.gid if name.endswith(".ini") else None
                replace(path,previous+extra if extra else b"",gid)
                with self.assertRaises(ValueError):
                    self.apply()
                path.unlink()
                if previous:
                    replace(path,previous,gid)
        self.s.call.assert_not_called()

    def test_links_and_bad_modes_rejected(self):
        self.plan.marker.symlink_to(self.plan.host)
        with self.assertRaises(OSError):
            self.apply()
        self.plan.marker.unlink()
        self.plan.host.chmod(0o666)
        with self.assertRaises(ValueError):
            self.apply()
        self.s.call.assert_not_called()

    def test_partial_write_is_recoverable_without_direct_fallback(self):
        def fail_before_marker(path, content, group=None):
            if path.name == FLAG:
                raise PowerLoss()
            replace(path,content,group)
        with patch("route_switch.replace",side_effect=fail_before_marker), self.assertRaises(PowerLoss):
            self.apply()
        self.assertEqual(Plan(self.root,self.gid).layout,"interrupted")
        with self.assertRaises(ValueError):
            enabled(self.root)
        self.assertEqual(self.apply(),"paired")
        self.assertEqual(self.plan.host.read_bytes(),self.plan.new)
        self.assertTrue(enabled(self.root))

    def test_no_downgrade_when_repair_fails(self):
        replace(self.plan.host,self.plan.new,self.gid)
        replace(self.plan.marker,MARKER)
        self.ready.return_value = False
        def broken(action, name):
            if (action,name)==("start",GUARD):
                raise RuntimeError("no listener")
            self.manage(action,name)
        self.s.call.side_effect = broken
        with self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.plan.host.read_bytes(),self.plan.new)
        self.assertTrue(enabled(self.root))
        self.assertFalse(self.live[HOST_UNIT])

    def test_no_commit_without_heartbeat(self):
        self.ready.return_value = False
        with patch("route_switch.monotonic",side_effect=[0,31,32]), self.assertRaises(TimeoutError):
            self.apply()
        self.assertEqual(self.plan.host.read_bytes(),self.plan.old)
        self.assertFalse(enabled(self.root))
        self.assertTrue(self.live[HOST_UNIT])
        self.assertFalse(self.live[GUARD])

    def test_port_owner_and_package_checked_first(self):
        self.owns.return_value = False
        with self.assertRaises(ValueError):
            self.apply()
        self.owns.return_value = True
        self.s.verify_unit.side_effect = ValueError("unit mismatch")
        with self.assertRaises(ValueError):
            self.apply()
        self.s.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
