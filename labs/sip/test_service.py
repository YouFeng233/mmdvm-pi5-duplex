# SPDX-License-Identifier: GPL-2.0-or-later
"""Reject ambiguous addressing before opening the subscriber or a radio socket."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bridge_service import config
from dmr_dashboard.sip_plan import PHONE, PRESET_FILE, RING_GROUP, REPLY


class ServiceConfig(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = dict(station=1000999,members=[1000021],host=62032,gateway=62031,bridge=62035)

    def load(self, **items):
        (self.root/"bridge.json").write_text(json.dumps({**self.base,**items}))
        return config(self.root)

    def test_inbound_only(self):
        _,book,p = self.load()
        self.assertIsNone(book)
        self.assertEqual(p.members,{1000021})
        self.assertEqual(p.contacts,{REPLY:"mobile"})
        self.assertFalse(p.outgoing)

    def test_no_implicit_users_or_routes(self):
        (self.root/PRESET_FILE).write_text(json.dumps({str(PHONE):"0491570006"}))
        _,book,p = self.load(members=[1000023,1000024])
        self.assertEqual(p.members,{1000023,1000024})
        self.assertEqual(p.outgoing,{PHONE})
        self.assertEqual(p.contacts[PHONE],book.aliases[PHONE])

    def test_station_membership_must_be_explicit(self):
        _,_,p = self.load()
        self.assertNotIn(self.base["station"],p.members)
        _,_,p = self.load(members=[1000021,self.base["station"]])
        self.assertEqual(p.members,{1000021,1000999})

    def test_collisions(self):
        for members in ([],[False],[1000021,1000021],[1000999,1000999],[RING_GROUP],
                        [1,2,3],[20],["1000021"],[0],[16777215]):
            with self.subTest(members=members), self.assertRaises(ValueError):
                self.load(members=members)

    def test_reject_invalid_routing(self):
        for change in (dict(host=62031),dict(bridge=15068),dict(host=True),
                       dict(gateway=65536),dict(station=PHONE),dict(udp="localhost")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.load(**change)
        (self.root/"bridge.json").write_text('{"host":1234,'+json.dumps(self.base)[1:])
        with self.assertRaises(ValueError):
            config(self.root)

    def test_invalid_book_cannot_enable_calls(self):
        for text in ("{","{}",json.dumps({str(REPLY):"0491570006"})):
            (self.root/PRESET_FILE).write_text(text)
            with self.assertRaises(ValueError):
                self.load()


if __name__ == "__main__":
    unittest.main()
