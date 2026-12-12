# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from unittest.mock import patch
from pickup import Pickup, REPLY, RING_GROUP

A, B, PHONE, HANG = 1000001, 1000002, 16000001, 16000098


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
        self.b = Pickup(A,B)
        self.b.sip("mobile","incoming",0)

    def test_private_source_pickup_and_duplicate_cannot_be_speech(self):
        for slot, user in ((1,A), (2,B)):
            b = Pickup(A,B)
            b.sip("mobile","incoming",0)
            b.offered_on(slot,.75)
            frames = list(reply(slot,user,7,REPLY,True))
            for i,raw in enumerate(frames):
                packet(b,raw,1+i*.06)
            self.assertEqual((b.slot,b.selected,b.state),(slot,user,"answering"))
            self.assertEqual(b.events.count(("answer","mobile")),1)
            b.sip("mobile","connected",1.3)
            with patch("bridge.clear_lc",return_value=dict(source=user,target=REPLY,private=True)):
                for i,raw in enumerate(frames):
                    b.rf(raw,2+i*.06)
            self.assertIsNone(b.ptt)
            self.assertNotIn("to_sip",[name for name,_ in b.events])

    def test_private_pickup_requires_matching_offer_and_fresh_call(self):
        b = self.b
        b.offered_on(2,.75)
        for frames in (reply(1,A,1,REPLY,True),reply(2,999,2,REPLY,True),
                       reply(2,A,3,REPLY,False),reply(2,A,4,RING_GROUP,True)):
            for raw in frames:
                packet(b,raw,1)
        self.assertFalse(b.pending)
        self.assertEqual(b.state,"ringing")
        first,voice,end = reply(2,B,5,REPLY,True)
        packet(b,first,1.1)
        packet(b,voice,1.16)
        b.sip("mobile","ended",1.18)
        packet(b,end,1.22)
        for raw in reply(2,A,6,REPLY,True):
            packet(b,raw,10)
        self.assertFalse({"answer","dial"} & {k for k,_ in b.events})
        self.assertEqual(b.state,"idle")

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
                     reply(1,A,4,PHONE,True),reply(1,999,5),reply(1,A,6,RING_GROUP,True),reply(1,A,7,20)]:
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


class DialTest(unittest.TestCase):
    def test_allowlist_and_cooldown(self):
        from test_policy import press
        second = PHONE + 1
        b = Pickup(A,B,{second:"contact-0"})
        for i, fld in enumerate([dict(target=PHONE),dict(target=second,src=999),
                                 dict(target=second,flags=0x80),dict(target=HANG)]):
            press(b,i,stream=100+i,**fld)
        self.assertEqual((b.state,b.slot),("idle",None))
        press(b,4,src=B,target=second,flags=0x40)
        self.assertEqual((b.state,b.slot,b.selected),("originating",1,B))
        self.assertEqual([v for k,v in b.events if k=="dial"],["contact-0"])
        press(b,5,src=A,target=HANG,flags=0x40,stream=2)
        press(b,6,src=B,target=HANG,flags=0xc0,stream=3)
        self.assertEqual(b.state,"originating")
        press(b,7,src=B,target=HANG,flags=0x40,stream=4)
        self.assertEqual((b.state,b.slot),("idle",None))
        press(b,8,src=B,target=second,stream=5)
        self.assertEqual(b.state,"idle")
        press(b,16,src=B,target=second,stream=6)
        self.assertEqual((b.state,b.slot),("originating",2))
        b.tick(47)
        self.assertEqual((b.state,b.slot),("idle",None))

    def test_partial_or_mixed_slot_cannot_dial(self):
        b = Pickup(A,B,{PHONE:"contact-0"})
        header,voice,end = reply(1,A,3,PHONE,True)
        with patch("bridge.clear_lc",return_value=dict(source=A,target=PHONE,private=True)):
            b.rf(header,0)
            b.rf(list(reply(2,A,3,PHONE,True))[1],.06)
            b.rf(end,.12)
            self.assertEqual((b.state,b.slot),("idle",None))
            b.rf(next(reply(2,A,4,PHONE,True)),2)
            b.tick(3)
        self.assertEqual((b.state,b.slot),("idle",None))
        self.assertNotIn(("dial","contact-0"),b.events)

    def test_late_terminator_after_public_activity(self):
        from local_path import LocalPath
        b = Pickup(A,B)
        b.sip("mobile","incoming",0)
        b.offered_on(1,.7)
        b.offered_on(2,.7)
        header,voice,end = reply(1,A,1)
        packet(b,header,1)
        packet(b,voice,1.1)
        path = LocalPath.__new__(LocalPath)
        path.policy, path.slots, path.busy = b,(),{}
        path.blocked = {}
        self.assertTrue(path.forward(next(reply(1,B,5,91)),False,1.13))
        packet(b,end,1.18)
        self.assertEqual(set(b.offered),{2})
        self.assertEqual(b.state,"ringing")
        self.assertFalse(b.pending)
        self.assertFalse(path.forward(next(reply(2,B,8,PHONE,True)),False,1.2))


if __name__ == "__main__":
    unittest.main()
