# SPDX-License-Identifier: GPL-2.0-or-later
"""Private virtual modem. Ensure public speech wins over telephone ringing."""
from contextlib import ExitStack
from time import monotonic

from check_slot import incoming, public_call
from duplex import Lab
from peers import isolated
from pickup import RING_GROUP
from dmr_dashboard.sip_plan import REPLY
from radio import OTHER, OWNER, SILENCE, STATION, burst, press, received, templates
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


def both_busy(lab, free):
    """Keep one public stream flowing through the other slot's pickup."""
    s, phone = lab.station, lab.phone
    assert s.peer[0] == "127.0.0.1"
    s.board.clear()
    phone.audio.clear()
    busy = 3-free
    targets = {1:91, 2:46001}
    frames = {k:templates(OTHER,v,"tg") for k,v in targets.items()}
    seq = {1:0, 2:0}

    def send(slot, end=False):
        n = seq[slot]
        i = (n-1)%6
        flag = 0x22 if end else (i or 0x10) if n else 0x21
        payload = frames[slot][-1 if end else 0] if end or not n else burst(frames[slot][1+i], SILENCE*3)
        raw = (b"DMRD"+bytes([n%256])+OTHER.to_bytes(3,"big")+targets[slot].to_bytes(3,"big")+
               STATION.to_bytes(4,"big")+bytes([flag | (0x80 if slot==2 else 0)])+
               (9000+slot).to_bytes(4,"little")+payload+bytes(2))
        s.sock.sendto(raw,s.peer)
        seq[slot] += 1

    def observed(slot):
        return received(s.board,[SILENCE*3],targets[slot],True,OTHER,slot)[1]

    def alert(slot):
        return received(s.board,phone.audio,RING_GROUP,True,REPLY,slot)[1]

    active = {1,2}
    step = lab.step
    due = monotonic()
    def pump():
        nonlocal due
        if monotonic() >= due:
            for slot in active:
                send(slot)
            due = monotonic()+.06
        step()

    lab.step = pump
    try:
        lab.until(lambda: min(observed(1),observed(2)) >= 8)
        incoming(lab)
        lab.wait(1.6)
        assert not lab.policy.offered and not alert(1) and not alert(2)
        active.remove(free)
        send(free,True)
        lab.until(lambda: alert(free)>=9 and free in lab.policy.offered,17)
        assert not alert(busy) and busy not in lab.policy.offered
        before = observed(busy)
        lab.wait(.55)
        press(s,lab.wait,RING_GROUP,slot=free,kind="tg",source=OWNER)
        lab.until(lambda: lab.policy.state=="connected" and "connected" in lab.mobile.events)
        connected = observed(busy)
        lab.wait(.85)
        assert observed(busy) >= connected + 8
        assert lab.policy.slot==free and lab.policy.selected==OWNER
        assert received(s.board,phone.audio,OWNER,source=REPLY,slot=free)[1]>=3
        assert not received(s.board,phone.audio,OWNER,source=REPLY,slot=busy)[0]
        assert observed(busy)>=before+15 and not alert(busy) and not s.uplink
        lab.mobile.send("H")
        lab.until(lambda: lab.policy.state=="idle" and "ended" in lab.mobile.events)
    finally:
        lab.step = step
        for slot in active:
            send(slot,True)
    lab.wait(2.2)
    print("Both busy, TS",free,"released and answered, other public slot continued")


if __name__ == "__main__":
    isolated()
    with ExitStack() as stack:
        lab = Lab(stack,InboundPair,dual=True)
        check(lab,2,False)
        check(lab,1,True)
        both_busy(lab,1)
        both_busy(lab,2)
