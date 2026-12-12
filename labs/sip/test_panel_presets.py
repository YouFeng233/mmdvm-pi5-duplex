# SPDX-License-Identifier: GPL-2.0-or-later
"""Source-tree integration check. No live dashboard, network or radio."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dmr_dashboard.control import Controller
from presets import Contacts


class PanelPresets(unittest.TestCase):
    def test_bridge_uses_panel_wire_format(self):
        from check_profile_bridge import profile
        from dmr_dashboard.sip_account import encode

        for proto in ("udp","tcp"):
            # The dashboard deliberately excludes loopback servers. Substitute
            # only the server field when comparing the isolated credential.
            _,raw = encode(dict(provider="custom", server="proxy.invalid", domain="voice.invalid",
                                port=15066, transport=proto, username="radio", auth="line-auth",
                                password="isolated-test-fixture"))
            self.assertEqual(raw.replace(b"\nproxy.invalid\n",b"\n127.0.0.1\n"),profile(15066,proto))

    def test_handset_draft_is_a_bridge_snapshot(self):
        from bridge_service import config
        from service_credentials import verify_ports
        with TemporaryDirectory() as tmp:
            directory=Path(tmp)/"etc/mmdvm-dmr"
            controller=Controller(directory,dry_run=True)
            controller.execute(dict(operation="apply",settings=dict(callsign="TEST1",dmr_id=1000999)))
            listing=controller.execute(dict(operation="sip_status"))["handsets"]
            controller.execute(dict(operation="sip_handsets",settings=dict(
                members=[1000021,1000999],revision=listing["revision"])))
            (directory/"sip-handsets-v1.json").rename(directory/"bridge.json")
            cfg,book,p=config(directory,allow_presets=False)
            verify_ports(cfg)
            self.assertEqual(p.members,{1000021,1000999})
            self.assertFalse(book or p.outgoing)

    def test_control_file_to_private_selector(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)/"etc/mmdvm-dmr"
            controller = Controller(directory,dry_run=True)
            first, second = 16000001,16000002

            def save(alias, number):
                return controller.execute({"operation":"sip_preset",
                                           "settings":{"id":str(alias),"number":number}})

            def load():
                return Contacts.from_panel(directory,reserved={16000098,16000095,20})

            self.assertEqual(save(second,"+61491570156")["presets"][str(second)],"0156")
            second_only = load()
            self.assertNotIn(first,second_only.aliases)
            with self.assertRaises(ValueError):
                save(first,"0491570156")
            self.assertEqual(save(first,"0491570006")["presets"][str(first)],"0006")
            book = load()
            for alias, expected in [(first,b"0491570006"),(second,b"0491570156")]:
                command = book.selector(book.aliases[alias])
                self.assertEqual(len(command),2)
                self.assertEqual(command[0],ord("P"))
                self.assertEqual(book.provision().splitlines()[command[1]],expected)
                self.assertNotIn(expected.decode(),repr(book))
            save(first,None)
            self.assertNotIn(first,load().aliases)
            save(second,None)
            with self.assertRaises(ValueError):
                load()


if __name__ == "__main__":
    unittest.main()
