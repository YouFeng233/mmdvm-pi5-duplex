# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic time and process handles. Does not open any sockets."""
from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from call_engine import CallEngine
from local_path import LocalPath
from route_guard import Link, PublicVoice
from pickup import Pickup, REPLY
from test_pickup import A, B, PHONE, HANG, reply


class LinkTest(unittest.TestCase):
    def test_silent_peer_requires_two_fresh_pings(self):
        link = Link()
        link.ping(True,0)
        self.assertFalse(link.check(1))
        link.ping(False,2)
        self.assertTrue(link.check(12))
        link.ping(False,13)
        self.assertFalse(link.check(16))
        # The surviving peer's pre-fault heartbeat must not revive the call.
        link.ping(True,17)
        self.assertFalse(link.check(17))
        link.ping(False,18)
        self.assertTrue(link.check(18))
        self.assertEqual(link.generation,1)

    def test_process_exit_and_replacement(self):
        a,b = Mock(),Mock()
        a.poll.return_value = b.poll.return_value = None
        link = Link()
        link.watch([a,b])
        link.ping(True,0)
        link.ping(False,1)
        self.assertTrue(link.check(5))
        a.poll.return_value = 1
        link.ping(True,6)
        self.assertFalse(link.check(6))
        link.watch([b,b])
        link.ping(False,9)
        self.assertFalse(link.check(9))
        link.ping(True,11)
        self.assertTrue(link.check(11))
        link.watch([b,Mock()])
        self.assertFalse(link.check(12))


class FailureTest(unittest.TestCase):
    def setUp(self):
        self.policy = Pickup(A,B)
        self.policy.selected = A
        self.policy.endpoint = "mobile"
        self.policy.slot = 1
        self.policy.alias = REPLY
        self.policy.state = "connected"
        self.policy.deadline = 200
        self.radio = SimpleNamespace(proc=Mock(),pump=Mock(),events=[],samples=[],send=Mock())
        self.radio.proc.poll.return_value = None
        self.path = LocalPath.__new__(LocalPath)
        self.path.link = Link()
        self.path.up = True
        self.path.fault = False
        self.path.policy = self.policy
        self.path.uplink = []
        self.path.slots = ()
        self.path.busy = {}
        self.path.public = PublicVoice()
        self.path.hold = {}
        self.path.trial = None
        self.path.alert_until = {}
        self.path.dropped = 0
        self.engine = CallEngine(ExitStack(),self.radio,self.path,self.policy,b"",None,None,True)

    def test_ringing_wrong_contact_never_reaches_public_or_answers(self):
        for slot,member in ((1,A),(2,B)):
            self.policy.reset()
            self.policy.sip("mobile","incoming",1)
            self.policy.offered_on(slot,2)
            self.policy.pending[slot] = object()
            self.path.alert_until[slot] = 5
            stream = list(reply(slot,member,51,91))
            self.assertFalse(self.path.forward(stream[0],True,2.1))
            self.assertNotIn(slot,self.policy.offered)
            self.assertFalse(self.policy.pending)
            self.assertEqual(self.policy.state,"ringing")
            self.assertFalse(self.path.uplink)
            self.policy.sip("mobile","ended",2.2)
            self.assertFalse(self.path.forward(next(reply(slot,member,52,91)),True,2.3))
            self.assertFalse(self.path.forward(stream[1],True,6))
            self.assertTrue(self.path.forward(next(reply(slot,member,53,91)),True,6.1))

    def test_late_default_reply_between_prompts_is_still_private(self):
        self.policy.reset()
        self.policy.sip("mobile","incoming",1)
        self.policy.offered_on(1,1.8)
        self.path.alert_until[1] = 4.8
        self.assertFalse(self.path.forward(next(reply(1,A,54,91)),True,4.9))
        self.assertFalse(self.policy.pending or self.path.uplink)
        self.assertEqual(self.policy.state,"ringing")

    def test_other_slot_works_and_late_second_answer_cannot_leak(self):
        self.policy.reset()
        self.policy.sip("mobile","incoming",1)
        self.path.alert_until[2] = 5
        self.assertTrue(self.path.forward(next(reply(1,A,55,91)),True,2))
        self.policy.state, self.policy.slot, self.policy.selected = "connected",1,A
        self.assertFalse(self.path.forward(next(reply(2,B,56,91)),True,2.5))
        self.assertTrue(self.path.forward(next(reply(2,B,57,91)),True,5.1))

    def test_stop_on_failed_renewal(self):
        self.radio.events.extend(["offline","connected"])
        self.radio.samples.append(bytes(320))
        self.engine.queue.append(bytes(27))
        self.engine.parts.append(bytes(9))
        self.policy.events.append(("dial","mobile"))
        self.engine.process(2)
        self.radio.send.assert_called_once_with("H")
        self.assertFalse(self.radio.events or self.radio.samples or self.policy.events)
        self.assertFalse(self.engine.queue or self.engine.parts or self.engine.online)
        self.assertEqual(self.policy.state,"idle")
        self.assertIn(A,self.path.hold)
        self.radio.events.append("online")
        self.engine.process(5)
        self.assertTrue(self.engine.online)
        self.assertEqual(self.policy.state,"idle")
        self.radio.send.assert_called_once_with("H")

    def test_public_fallback_suppresses_cues_for_whole_transmission(self):
        header,voice,end = reply(1,A,33,91)
        for now,raw in ((1,header),(1.2,voice),(2.8,voice),(3.5,end)):
            self.assertFalse(self.path.forward(raw,True,now))
            self.assertGreaterEqual(self.policy.quiet_until,now+.35)
            self.assertEqual(self.policy.refresh,now+2)
        self.assertFalse(self.path.uplink)

    def test_one_private_retry_on_release_only(self):
        for target in (91,16000095):
            self.policy.events.clear()
            for now,raw in zip((1,1.1,1.2),reply(1,A,target,target)):
                self.assertFalse(self.path.forward(raw,True,now))
                self.policy.tick(now)
            self.policy.tick(1.5)
            self.assertEqual(self.policy.events,[("silence",None)])
            self.policy.tick(1.56)
            self.policy.tick(1.9)
            self.assertEqual(self.policy.events,[("silence",None),("retry_cue",None)])
            self.assertEqual((self.policy.selected,self.policy.slot),(A,1))

    def test_lost_terminator_and_call_ended(self):
        header,voice,_ = reply(1,A,25,91)
        for raw in (header,voice):
            self.assertFalse(self.path.forward(raw,True,1))
        self.policy.tick(1.6)
        self.assertIsNotNone(self.policy.retry_at)
        self.policy.tick(1.7)
        self.assertIn(("retry_cue",None),self.policy.events)
        self.policy.events.clear()
        self.path.forward(header,True,2)
        self.policy.sip("mobile","ended",2.2)
        self.policy.tick(3)
        self.assertIsNone(self.policy.retry_at)
        self.assertNotIn(("retry_cue",None),self.policy.events)

    def test_other_member_or_other_slot_cannot_trigger_retry(self):
        for slot,user in ((1,B),(2,A)):
            for raw in reply(slot,user,32,91):
                self.path.forward(raw,True,1)
        self.assertIsNone(self.policy.retry_at)

    def test_new_private_ptt_cancels_pending_tone(self):
        from unittest.mock import patch
        for raw in reply(1,A,91,91):
            self.path.forward(raw,True,1)
        self.assertIsNotNone(self.policy.retry_at)
        with patch("bridge.clear_lc",return_value=dict(source=A,target=REPLY,private=True)):
            self.policy.rf(next(reply(1,A,42,REPLY,True)),1.2)
        self.policy.tick(1.4)
        self.assertTrue(self.policy.ptt)
        self.assertIsNone(self.policy.retry_at)
        self.assertNotIn(("retry_cue",None),self.policy.events)

    def test_disconnect_drops_pending_tone(self):
        for raw in reply(1,A,91,91):
            self.path.forward(raw,True,1)
        self.assertIsNotNone(self.policy.retry_at)
        self.engine.disconnect(1.2,sip_alive=False)
        self.policy.tick(1.5)
        self.assertFalse(self.policy.events or self.engine.queue)
        self.assertIsNone(self.policy.retry_at)

    def test_interrupted_speech_protects_next_default_ptt(self):
        for slot,event in ((1,"ended"),(2,"failed"),(2,None)):
            with self.subTest(slot=slot,event=event):
                b = self.policy
                b.slot, b.selected, b.state = slot,A,"connected"
                b.endpoint, b.alias = "mobile",REPLY
                b.ptt, b.last_seen = (7,REPLY,A),1.9
                b.deadline = 2 if event is None else 50
                self.path.hold.clear()
                if event:
                    self.radio.events.append(event)
                self.engine.process(2)
                self.assertEqual(b.state,"idle")
                self.assertFalse(self.path.forward(next(reply(slot,A,8,91)),True,2.1))
                self.assertTrue(self.path.forward(next(reply(slot,B,9,91)),True,2.2))
                self.assertFalse(self.path.forward(next(reply(slot,A,8,91)),True,10.1))
                self.assertTrue(self.path.forward(next(reply(slot,A,10,91)),True,10.2))
                self.path.public = PublicVoice()

    def test_normal_remote_hangup_restores_public_immediately(self):
        self.radio.events.append("ended")
        self.engine.process(2)
        self.assertTrue(self.path.forward(next(reply(1,A,8,91)),True,2.1))

    def test_public_tail_cannot_follow_fresh_stream(self):
        public = list(reply(1,A,1,91))
        other = list(reply(1,B,2,91))
        self.assertFalse(self.path.forward(public[0],True,1))
        self.engine.disconnect(2,sip_alive=True)
        self.assertFalse(self.path.forward(public[1],True,2.1))
        self.assertTrue(self.path.forward(other[0],True,2.2))
        self.assertFalse(self.path.forward(public[2],True,10.5))
        self.assertTrue(self.path.forward(next(reply(1,A,3,91)),True,11))

    def test_changed_address_does_not_reclassify_phone_audio(self):
        self.policy.reset()
        for direction in (True,False):
            for slot in (1,2):
                p = self.path
                stream = slot + (20 if direction else 0)
                self.assertFalse(p.forward(next(reply(slot,A,stream,PHONE,True)),direction,1))
                for raw in reply(slot,A,stream,91):
                    self.assertFalse(p.forward(raw,direction,1.2))
                # A separate stream from the same radio still works.
                self.assertTrue(p.forward(next(reply(slot,A,stream+100,91)),direction,2))
                self.assertFalse(p.forward(list(reply(slot,A,stream,91))[2],direction,2.2))
                self.assertTrue(p.forward(next(reply(slot,A,stream,91)),direction,15))

    def test_reserved_never_public_even_without_peers(self):
        self.path.check_link(3)
        self.assertTrue(self.path.fault)
        self.engine.service()
        self.assertFalse(self.path.up)
        self.assertEqual(self.policy.state,"idle")
        for slot in (1,2):
            for target in (20,*range(16000000,16001000)):
                for raw in reply(slot,A,10,target,True):
                    self.assertFalse(self.path.forward(raw,True,4))
                    self.assertFalse(self.path.forward(raw,False,4))
        self.assertFalse(self.path.uplink)


if __name__ == "__main__":
    unittest.main()
