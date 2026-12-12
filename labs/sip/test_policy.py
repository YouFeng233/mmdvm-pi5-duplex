# SPDX-License-Identifier: GPL-2.0-or-later
"""No network, credentials or native binaries needed."""
import unittest
from unittest.mock import patch
from bridge import Bridge

OWNER, OTHER, CONTACT, HANG, GROUP = 1000001,1000002,16000001,16000002,16000003
MOBILE = "mobile"
LOUD = b"\0\x10"*160


def policy(mode="ivr"):
    return Bridge(OWNER, 2, {CONTACT:MOBILE}, HANG, mode=mode, group=GROUP,
                  extensions={"21":OWNER, "22":OTHER}, group_extension="20")


def press(b, start, src=OWNER, target=CONTACT, stream=1, flags=0xc0,
          seq=(0,1,2), voice=0x10):
    for i,(n,kind) in enumerate(zip(seq,(0x21,voice,0x22))):
        frame = (b"DMRD"+bytes([n])+src.to_bytes(3,"big")+target.to_bytes(3,"big")
                 +bytes(4)+bytes([flags|kind])+stream.to_bytes(4,"little")+bytes(35))
        with patch("bridge.clear_lc",return_value=dict(private=True,source=src,target=target)):
            b.rf(frame,start+i*.06)


def incoming(ext):
    b = policy()
    b.sip(MOBILE,"incoming",0)
    b.sip(MOBILE,"connected",.2)
    for i,digit in enumerate(ext):
        b.sip(MOBILE,"digit:"+digit,.5+i*.2)
    return b


class PolicyTest(unittest.TestCase):
    def test_decline(self):
        b = policy()
        b.sip("stranger","incoming",0)
        b.sip(MOBILE,"incoming",1,busy=True)
        self.assertEqual(b.events,[("reject","stranger"),("reject",MOBILE)])
        self.assertEqual("idle",b.state)

    def test_no_dial_strings(self):
        for opts in (dict(flags=0x80), dict(flags=0x40), dict(target=91), dict(src=1234),
                     dict(target=GROUP),dict(seq=(0,1,3)),dict(voice=0x20),dict(voice=1)):
            b = policy()
            press(b,0,**opts)
            self.assertNotIn(("dial",MOBILE), b.events)
            self.assertEqual("idle",b.state)

    def test_duplicate_and_timeout(self):
        b=policy()
        press(b,0,seq=(255,0,1))
        self.assertEqual("originating",b.state)
        b.tick(32)
        self.assertIn(("release",MOBILE),b.events)
        press(b,33)
        self.assertEqual("idle",b.state)
        self.assertEqual(b.events.count(("dial",MOBILE)),1)

    def test_invalid_ivr(self):
        for digits in ("", "2", "23", "0300", "#", "x"):
            b=incoming(digits)
            b.pcm(MOBILE,LOUD,2)
            b.tick(14)
            self.assertEqual("idle",b.state)
            self.assertFalse({"route","alert","to_dmr"} & {ev for ev,_ in b.events})

    def test_direct_extension(self):
        b=incoming("22")
        self.assertIn(("alert",(OTHER,False)),b.events)
        press(b,1)
        self.assertEqual("ringing",b.state)
        press(b,2,src=OTHER)
        self.assertEqual("connected",b.state)
        self.assertIn(("route",OTHER),b.events)
        self.assertEqual(1,b.events.count(("answer",MOBILE)))

    def test_group_race(self):
        b=incoming("20")
        b.pcm(MOBILE,LOUD,.8)
        self.assertIn(("alert",(GROUP,True)),b.events)
        self.assertNotIn(("to_dmr",LOUD),b.events)
        press(b,1,src=OTHER)
        press(b,2,src=OWNER)
        press(b,3,src=OWNER,target=HANG)
        self.assertEqual((b.state,b.selected),("connected",OTHER))
        self.assertNotIn("to_sip",[e for e,_ in b.events])
        b.pcm(MOBILE,LOUD,4)
        self.assertIn(("to_dmr",LOUD),b.events)
        b.tick(4.5)
        self.assertIn(("end_audio",CONTACT),b.events)
        b.tick(182)
        self.assertEqual("idle",b.state)

    def test_hangup_before_answer(self):
        b=incoming("20")
        b.sip(MOBILE,"ended",1)
        b.tick(7)
        self.assertEqual("idle",b.state)
        self.assertEqual(1,sum(k=="alert" for k,v in b.events))

    def test_bad_settings(self):
        for kwargs in (dict(group=OWNER),dict(mode="ivr"),dict(extensions={"99":CONTACT}),
                       dict(group_extension="20"),dict(extensions={"x":OTHER})):
            with self.assertRaises(ValueError):
                Bridge(OWNER,2,{CONTACT:MOBILE},HANG,**kwargs)


if __name__ == "__main__":
    unittest.main()
