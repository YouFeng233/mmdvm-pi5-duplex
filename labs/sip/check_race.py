# SPDX-License-Identifier: GPL-2.0-or-later
"""Transmit two overlapping *virtual* PTT replies through the real Host."""
from contextlib import ExitStack

from duplex import Lab
from media import SILENCE
from peers import isolated
from pickup import RING_GROUP
from dmr_dashboard.sip_plan import REPLY
from radio import OWNER, OTHER, HANG, WAKE, burst, press, received, templates
from subscriber import InboundPair


def race(lab, winner):
    s = lab.station
    users = {1:OWNER, 2:OTHER}
    # Exercise both return modes in the same contention window.
    frames = {1:templates(users[1],RING_GROUP,"tg"), 2:templates(users[2],REPLY,"pc")}
    lab.mobile.events.clear()
    lab.mobile.send("D")
    lab.until(lambda: set(lab.policy.offered) == {1,2})
    lab.wait(.7)
    s.board.clear()
    lab.phone.audio.clear()
    if not s.tx:
        s.packet(0x18,b"\xc3"+WAKE)
        lab.wait(.4)
        assert s.tx
    # The loser starts first but is still speaking when the winner releases.
    order = (3-winner,winner)
    command = {1:0x18,2:0x1a}
    for slot in order:
        s.packet(command[slot],b"\x41"+frames[slot][0])
        lab.wait(.018)
    lab.wait(.045)
    for slot in order:
        s.packet(command[slot],b"\x20"+burst(frames[slot][1],SILENCE*3))
    lab.wait(.065)
    assert set(lab.policy.pending) == {1,2}, lab.policy.pending
    assert "connected" not in lab.mobile.events
    for slot in reversed(order):
        s.packet(command[slot],b"\x42"+frames[slot][-1])
        lab.wait(.065)
    lab.wait(.15)
    for slot in order:
        s.packet(command[slot]+1)
    lab.until(lambda: "connected" in lab.mobile.events)
    lab.wait(.9)
    assert lab.mobile.events.count("connected") == 1
    assert lab.policy.selected == users[winner] and lab.policy.slot == winner
    assert received(s.board,lab.phone.audio,users[winner],source=REPLY,slot=winner)[1] >= 3
    for slot in (1,2):
        assert not received(s.board,lab.phone.audio,users[3-winner],source=REPLY,slot=slot)[0]
        assert not received(s.board,lab.phone.audio,RING_GROUP,True,source=REPLY,slot=slot)[0]
    press(s,lab.wait,HANG,source=users[3-winner],slot=3-winner)
    assert lab.policy.state == "connected"
    lab.mobile.send("H")
    lab.until(lambda: lab.policy.state=="idle" and "ended" in lab.mobile.events)
    lab.wait(1)
    assert not s.uplink
    print("Group and private PTT overlap, only TS",winner,"connected, no group or loser route")


if __name__ == "__main__":
    isolated()
    with ExitStack() as stack:
        lab = Lab(stack,InboundPair,dual=True)
        race(lab,1)
        race(lab,2)
