# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual Host, Gateway and PJSIP endpoints, loopback only, no handset or carrier."""
from contextlib import ExitStack
import struct

from duplex import Lab
from air_frames import encode
from media import SILENCE, retry_tone, test_tone
from peers import isolated
from pickup import RING_GROUP
from dmr_dashboard.sip_plan import REPLY
from radio import OWNER, OTHER, HANG, press, received
from subscriber import InboundPair


def check(lab, slot, caller, *, private=False):
    s, phone, mobile = lab.station, lab.phone, lab.mobile
    other = OTHER if caller == OWNER else OWNER
    public = 91 if slot == 1 else 46001
    mobile.events.clear()
    s.board.clear()
    phone.audio.clear()
    s.uplink.clear()
    mobile.send("D")
    lab.until(lambda: lab.policy.state == "ringing" and "ringing" in mobile.events)
    lab.wait(1.65)
    for side in (1, 2):
        assert received(s.board, phone.audio, RING_GROUP, True, source=REPLY,slot=side)[1] >= 9
    assert "connected" not in mobile.events
    s.board.clear()
    phone.audio.clear()
    press(s, lab.wait, REPLY if private else RING_GROUP, slot=slot, source=caller,
          kind="pc" if private else "tg")
    lab.until(lambda: lab.policy.state == "connected" and "connected" in mobile.events)
    lab.wait(.85)
    assert lab.policy.slot == slot and lab.policy.selected == caller
    assert received(s.board, phone.audio, caller, source=REPLY,slot=slot)[1] >= 3
    assert not received(s.board, phone.audio, caller, source=REPLY,slot=3-slot)[0]
    print("TS", slot, "private" if private else "group", "PTT, private connect tone on winner slot", flush=True)

    press(s, lab.wait, RING_GROUP, slot=3-slot, source=other, kind="tg")
    press(s, lab.wait, HANG, slot=slot, source=other)
    assert lab.policy.state == "connected" and lab.policy.selected == caller
    s.board.clear()
    phone.audio.clear()
    mobile.samples.clear()
    # Let several silent refreshes pass, then simulate a radio that still falls back.
    lab.wait(8.1)
    assert received(s.board, phone.audio, caller, source=REPLY,slot=slot)[1] >= 6
    s.board.clear()
    dropped = phone.dropped
    press(s, lab.wait, public, payload=lab.speech, slot=slot, source=caller, kind="tg")
    assert phone.dropped > dropped and not s.uplink
    loud = lambda: sum(max(map(abs, struct.unpack("<160h", x))) > 500 for x in mobile.samples)
    retry = encode(map(retry_tone,range(27)))
    expected = [retry[i:i+27] for i in range(0,len(retry),27)]
    lab.wait(1.15)
    assert received(s.board,expected,caller,source=REPLY,slot=slot)[1] >= 6
    assert not received(s.board,expected,caller,source=REPLY,slot=3-slot)[0]
    assert not received(s.board,expected,other,source=REPLY,slot=slot)[0]
    assert not received(s.board,expected,RING_GROUP,True,source=REPLY,slot=slot)[0]
    assert loud() == 0 and not s.uplink
    print("TS",slot,"private retry cue after blocked group reply")
    press(s, lab.wait, REPLY, payload=lab.speech, slot=slot, source=caller)
    lab.wait(.45)
    assert loud() >= 20, loud()
    print("TS", slot, "fallback blocked, private uplink loud PCM frames", loud(), flush=True)
    before = len(phone.audio)
    for i in range(66):
        mobile.feed(test_tone(i, 730))
        lab.wait(.019)
    lab.wait(1.65)
    speech = [a for a in phone.audio[before:] if a != SILENCE * 3]
    assert received(s.board, speech, caller, source=REPLY,slot=slot)[1] >= 12
    for side in (1, 2):
        lab.wait(.06)
        assert not received(s.board, phone.audio, RING_GROUP, True, source=REPLY,slot=side)[0]
        assert not received(s.board, phone.audio, other, source=REPLY,slot=side)[0]
    assert not received(s.board, phone.audio, caller, source=REPLY,slot=3-slot)[0]
    assert not s.uplink
    lab.wait(.1)
    mobile.send("H")
    lab.until(lambda: lab.policy.state == "idle" and "ended" in mobile.events)
    lab.wait(1.1)
    assert lab.policy.slot is None and not lab.transmitting and not lab.queue
    press(s, lab.wait, public, slot=slot, source=caller, kind="tg")
    assert "No reply from the modem" not in (s.root / "Host.log").read_text()
    assert len(s.uplink) >= 3 and all(int.from_bytes(f[8:11], "big") == public for f in s.uplink)
    print("TS", slot, "private speech bursts", len(speech), "public restored", public, flush=True)


if __name__ == "__main__":
    isolated()
    with ExitStack() as stack:
        lab = Lab(stack, InboundPair, dual=True)
        check(lab, 1, OWNER, private=True)
        lab.wait(1)
        check(lab, 2, OTHER, private=True)
