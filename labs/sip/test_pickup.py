# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from unittest.mock import patch
from pickup import Pickup, RING_GROUP

A, B, PHONE, HANG = 1000001, 1000002, 16000001, 16000002


def reply(slot, source, stream, target=RING_GROUP, private=False):
    for n, kind in enumerate((0x21, 0x10, 0x22)):
        flags = (0x80 if slot == 2 else 0) | (0x40 if private else 0) | kind
        yield (b"DMRD" + bytes([n]) + source.to_bytes(3, "big") + target.to_bytes(3, "big") +
               bytes(4) + bytes([flags]) + stream.to_bytes(4, "little") + bytes(35))


def packet(b, raw, now):
    lc = dict(source=int.from_bytes(raw[5:8],"big"), target=int.from_bytes(raw[8:11],"big"),
              private=bool(raw[15] & 0x40))
    with patch("pickup.clear_lc",return_value=lc):
        b.rf(raw, now)


class DualTest(unittest.TestCase):
    def setUp(self):
        self.b = Pickup(A, B, PHONE, HANG)
        self.b.sip("mobile","incoming",0)

    def test_simultaneous(self):
        b = self.b
        b.offered_on(1,.75)
        b.offered_on(2,.75)
        first = list(reply(1,A,1))
        second = list(reply(2,B,1))
        for i, raw in enumerate([first[0],second[0],first[1],second[1],second[2],first[2]]):
            packet(b,raw,1+i*.04)
        self.assertEqual((b.slot,b.selected,b.state),(2,B,"answering"))
        self.assertEqual(b.events.count(("answer","mobile")),1)
        b.sip("mobile","connected",1.5)
        b.tick(1.6)
        self.assertIn(("route",B),b.events)
        self.assertIn(("private_cue",True),b.events)
        self.assertFalse(b.pending)
        b.sip("mobile","ended",2)
        self.assertEqual((b.slot,b.selected,b.state),(None,None,"idle"))

    def test_no_pickup_on_busy_unsignalled_slot_or_normal_ptt(self):
        b = self.b
        b.offered_on(1,.75)
        for item in [reply(2,B,1), reply(1,A,2,91),reply(1,A,3,46001),
                     reply(1,A,4,PHONE,True),reply(1,999,5),reply(1,A,6,20,True)]:
            for raw in item:
                packet(b,raw,1)
        self.assertEqual(b.state,"ringing")
        for raw in reply(1,A,7):
            packet(b,raw,3.88)
        self.assertEqual(b.state,"ringing")

    def test_cancel_no_late_pickup_or_redial(self):
        b = self.b
        b.offered_on(2,.75)
        a, v, end = reply(2,B,3)
        packet(b,a,1)
        packet(b,v,1.1)
        b.sip("mobile","ended",1.15)
        packet(b,end,1.2)
        for raw in reply(2,A,4,PHONE,True):
            packet(b,raw,1.3)
        self.assertEqual(b.state,"idle")
        self.assertFalse({"answer","dial"} & {k for k,v in b.events})

    def test_refuse_partial_damaged_and_stale(self):
        b = self.b
        b.offered_on(1,.75)
        a, v, end = reply(1,A,3)
        packet(b,a,1)
        packet(b,end,1.2)
        for raw in [a,v,end]:
            packet(b,raw,1.3)
        a, v, end = reply(1,A,4)
        packet(b,a,1.5)
        packet(b,v,1.6)
        packet(b,end,2.6)
        a, v, end = reply(1,A,5)
        packet(b,a,2.8)
        packet(b,v,2.9)
        b.rf(end,3)
        self.assertEqual(b.state,"ringing")
        b.tick(26)
        self.assertEqual(b.state,"idle")
        self.assertNotIn(("answer","mobile"),b.events)


if __name__ == "__main__":
    unittest.main()
