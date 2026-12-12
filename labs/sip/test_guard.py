# SPDX-License-Identifier: GPL-2.0-or-later
"""Packet policy with a synthetic clock and no sockets."""
from dataclasses import replace
import unittest

from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.sip_plan import BASE, LAST, OLD_RING
from route_guard import PublicVoice, control
from test_pickup import A, B, reply


class VoiceTest(unittest.TestCase):
    def setUp(self):
        self.gate = PublicVoice()
        self.header, self.voice, end = map(parse, reply(1,A,7,91))
        self.end = replace(end, burst=bytes.fromhex(
            "02080c8c19701d0075a0750004ad5d7f77fd757964d80090038007c059c15b831e"))

    def test_header_and_end_must_match_envelope(self):
        for key, value in (("source", B), ("target", 92), ("private", True),
                           ("burst", bytes(33))):
            with self.subTest(field=key):
                gate = PublicVoice()
                self.assertFalse(gate.allow(replace(self.header, **{key:value}), True, 0))
                self.assertFalse(gate.allow(self.header, True, 1))
                self.assertTrue(gate.allow(self.header, True, 13))
                self.assertFalse(gate.allow(replace(self.end, **{key:value}), True, 14))
                self.assertFalse(gate.allow(self.voice, True, 14.1))

    def test_four_lanes_share_stream_number_only(self):
        for rf in (True,False):
            for slot in (1,2):
                self.assertTrue(self.gate.allow(replace(self.header, slot=slot), rf, 1))
        self.assertFalse(self.gate.allow(replace(self.voice, target=BASE+1), True, 1.1))
        for rf in (True,False):
            for slot in (1,2):
                self.assertEqual(self.gate.allow(replace(self.voice, slot=slot), rf, 1.2),
                                 not (rf and slot == 1))
        self.assertFalse(self.gate.allow(self.header, True, 1.3))
        self.assertTrue(self.gate.allow(self.end, False, 1.3))
        self.assertFalse(self.gate.allow(self.voice, False, 1.4))

    def test_after_restart_expiry_or_changed_address(self):
        for tail in (self.voice, self.end):
            self.assertFalse(PublicVoice().allow(tail, True, 1))
        for bad in (dict(source=B),dict(target=92),dict(private=True),
                    dict(kind="privacy"),dict(kind="other")):
            gate = PublicVoice()
            self.assertTrue(gate.allow(self.header, True, 1))
            self.assertFalse(gate.allow(replace(self.voice, **bad), True, 1.2))
            self.assertFalse(gate.allow(self.voice, True, 1.3))
        self.assertTrue(self.gate.allow(self.header, True, 1))
        self.assertFalse(self.gate.allow(self.voice, True, 3))

    def test_phone_sources_targets_and_pressure(self):
        for n in (BASE, BASE+1, BASE+95, BASE+99, LAST, OLD_RING):
            for field in (("target",) if n == OLD_RING else ("source","target")):
                gate = PublicVoice()
                self.assertFalse(gate.allow(replace(self.voice, **{field:n}), False, 1))
                self.assertFalse(gate.allow(self.header, False, 1.1))
        for n in range(self.gate.limit+1):
            p = replace(self.header, target=BASE+1, stream=(n+1).to_bytes(4,"big"))
            self.assertFalse(self.gate.allow(p, True, 2))
        self.assertLessEqual(len(self.gate.blocked), self.gate.limit)
        self.assertFalse(self.gate.allow(self.header, True, 3))
        self.assertFalse(self.gate.allow(replace(self.voice, target=BASE+1), True, 13))
        self.assertFalse(self.gate.allow(self.header, True, 15))
        self.assertTrue(self.gate.allow(self.header, True, 28))

    def test_only_expected_controls(self):
        for rf in (True, False):
            self.assertTrue(control(b"DMRP",rf))
            self.assertEqual(control(b"DMRB",rf),not rf)
            for raw in (b"DMRG"+bytes(10), b"DMRA"+bytes(11), b"DMRT", b"DMRP ", b"DMRB!", b""):
                self.assertFalse(control(raw,rf))


if __name__ == "__main__":
    unittest.main()
