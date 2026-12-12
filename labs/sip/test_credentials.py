# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the two supported formats and explicit service grants without networking."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bridge_service import config
from check_profile_bridge import profile
from dmr_dashboard.sip_plan import PRESET_FILE
from service_credentials import account, directories, inputs, private_access, verify_ports


class Credentials(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.put("sip-line",profile(15066))
        self.put("sip-route-v1",b"local-v1\n")
        self.put("sip-policy",b"inbound-v1\n")
        self.put("bridge.json",json.dumps(dict(station=1000999,members=[1000999],host=62034,
                                                gateway=62031,bridge=62032)).encode())
        self.put(PRESET_FILE,b'{"16000001":"0491570006"}')

    def put(self,key,data):
        path = self.root/key
        path.write_bytes(data)
        path.chmod(0o600)

    def test_original_and_panel(self):
        user = b"1000021"
        converted = account(user+b"\n leading and trailing \n")
        self.assertEqual(converted.splitlines()[1],b" leading and trailing ")
        self.assertEqual(converted.splitlines()[3:7],[b"5060",b"udp",user,user])
        self.assertEqual(account(profile(15066)),profile(15066))
        for raw in (b"1\n",b"0\n\n",b"n\np\n",profile(15066)+b"0491570006\n",
                    b"1\npw\x00\n",b"1\npw",b"1\npw\nx\n"):
            with self.assertRaises(ValueError):
                account(raw)

    def test_inbound_ignores_stored_contacts(self):
        raw,allow = inputs(self.root)
        self.assertFalse(allow)
        cfg,book,p = config(self.root,allow_presets=allow)
        self.assertIsNone(book)
        self.assertFalse(p.outgoing)
        verify_ports(cfg)
        with self.assertRaises(ValueError):
            verify_ports(dict(cfg,host=62033))
        self.put("sip-policy",b"presets-v1\n")
        _,allow = inputs(self.root)
        self.assertTrue(allow)
        _,book,p = config(self.root,allow_presets=allow)
        self.assertEqual(p.outgoing,{16000001})

    def test_only_linked_trial_allows_trial_grant(self):
        for grant in (b"inbound-v1\n",b"presets-v1\n"):
            self.put("sip-policy",grant)
            with self.assertRaises(ValueError):
                inputs(self.root,trial=True)
        self.put("sip-policy",b"trial-v1\n")
        with self.assertRaises(ValueError):
            inputs(self.root)
        self.assertEqual(inputs(self.root,trial=True),(profile(15066),False))

    def test_reject_unsafe_credential(self):
        path = self.root/"sip-line"
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            inputs(self.root)
        path.unlink()
        path.symlink_to(self.root/"sip-route-v1")
        with self.assertRaises(OSError):
            inputs(self.root)

    def test_only_named_systemd_reader(self):
        from types import SimpleNamespace
        info = SimpleNamespace(st_uid=0,st_mode=0o100440)
        acl = bytes.fromhex("02000000 01000400ffffffff 02000400e8030000 "
                            "04000000ffffffff 10000400ffffffff 20000000ffffffff")
        with patch("os.geteuid",return_value=1000), patch("os.getxattr",return_value=acl) as get:
            self.assertTrue(private_access(3,info))
            for index in (16,22,38):
                changed = bytearray(acl)
                changed[index] ^= 4
                get.return_value = changed
                self.assertFalse(private_access(3,info))
            get.side_effect = OSError()
            self.assertFalse(private_access(3,info))

    def test_no_implicit_authorization(self):
        self.put("sip-policy",b"enabled\n")
        with self.assertRaises(ValueError):
            inputs(self.root)
        self.put("sip-policy",b"presets-v1\n")
        self.put("sip-route-v1",b"")
        with self.assertRaises(ValueError):
            inputs(self.root)

    def test_read_only_credentials_separate_from_state(self):
        runtime = self.root/"state-dir"
        runtime.mkdir(mode=0o700)
        with patch.dict(os.environ, CREDENTIALS_DIRECTORY=str(self.root),
                        RUNTIME_DIRECTORY=str(runtime)):
            self.assertEqual(directories(),(self.root,runtime))
            os.environ["RUNTIME_DIRECTORY"] = str(self.root)
            with self.assertRaises(ValueError):
                directories()


if __name__=="__main__":
    unittest.main()
