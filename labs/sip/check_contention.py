# SPDX-License-Identifier: GPL-2.0-or-later
"""Private virtual modem. Ensure public speech wins over telephone ringing."""
from contextlib import ExitStack
from time import monotonic

from check_slot import public_call
from duplex import Lab
from peers import isolated
from pickup import RING_GROUP
from dmr_dashboard.sip_plan import REPLY
from radio import received
from subscriber import InboundPair


def check(lab, slot, cancel):
    s, phone = lab.station, lab.phone
    s.board.clear()
    phone.audio.clear()
    ended = public_call(lab,False,slot=slot,overlap=2.8)
    def alert(side):
        return received(s.board,phone.audio,RING_GROUP,True,source=REPLY,slot=side)
    assert alert(slot) == (0,0), alert(slot)
    assert alert(3-slot)[1] >= 9, alert(3-slot)
    assert slot not in lab.policy.offered
    if not cancel:
        lab.until(lambda: alert(slot)[1] >= 9, 17)
        lab.until(lambda: slot in lab.policy.offered)
        print("TS",slot,"busy, other side alerted, retry after %.2fs" % (monotonic()-ended))
    lab.mobile.send("H")
    lab.until(lambda: lab.policy.state=="idle" and "ended" in lab.mobile.events)
    lab.wait(5 if cancel else 1)
    if cancel:
        assert alert(slot) == (0,0)
        print("TS",slot,"busy, caller canceled, no delayed alert")
    assert not lab.policy.offered and not lab.queue and not lab.transmitting
    assert not s.uplink and "connected" not in lab.mobile.events


if __name__ == "__main__":
    isolated()
    with ExitStack() as stack:
        lab = Lab(stack,InboundPair,dual=True)
        check(lab,2,False)
        check(lab,1,True)
