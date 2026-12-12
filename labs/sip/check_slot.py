# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional, disconnected contention check with the synthetic public master on TS2."""
from contextlib import ExitStack
from time import monotonic

from duplex import Lab
from peers import isolated
from radio import OTHER, SILENCE, STATION, burst, received, templates
from subscriber import InboundPair

TG = 46001


def public_call(lab, sustained, *, slot=2, overlap=None, blocked=False):
    target = TG if slot == 2 else 91
    station = lab.station
    assert station.peer[0] == "127.0.0.1"
    frames = templates(OTHER, target, "tg")

    def send(seq, flag, audio):
        raw = (b"DMRD" + bytes([seq % 256]) + OTHER.to_bytes(3, "big") +
               target.to_bytes(3, "big") + STATION.to_bytes(4, "big") +
               bytes([flag | (0x80 if slot == 2 else 0)]) + b"TEST" + audio + bytes(2))
        station.sock.sendto(raw, station.peer)
        lab.wait(.06)

    send(0, 0x21, frames[0])
    duration = overlap or (28 if sustained else .65)
    start = monotonic()
    seq = 0
    while monotonic() - start < duration:
        i = seq % 6
        seq += 1
        send(seq, i or 0x10, burst(frames[1+i], SILENCE * 3))
        if seq == 8 and (sustained or overlap):
            incoming(lab)
    send(seq+1, 0x22, frames[-1])
    ended = monotonic()
    lab.wait(.4)
    observed = received(station.board, [SILENCE * 3], target, True, OTHER, slot)
    if blocked:
        assert observed == (0,0), observed
    else:
        assert observed[1] >= (seq-5 if overlap else 3)
    return ended


def incoming(lab):
    lab.mobile.events.clear()
    lab.mobile.send("D")
    lab.until(lambda: lab.policy.state == "ringing" and "ringing" in lab.mobile.events)


def check(sustained):
    with ExitStack() as stack:
        lab = Lab(stack, InboundPair)
        ended = public_call(lab, sustained)

        def alert():
            return received(lab.station.board, lab.phone.audio)

        if sustained:
            assert lab.policy.state == "idle" and "ended" in lab.mobile.events
            assert len(lab.phone.audio) >= 12
            lab.wait(12)  # Check for stale audio after the gateway releases TS2.
            assert alert() == (0, 0)
            print("Busy through timeout, no alert delivered or replayed")
        else:
            incoming(lab)
            lab.until(lambda: len(lab.phone.audio) >= 12)
            assert alert() == (0, 0), "first alert interrupted the public slot hold"
            lab.until(lambda: alert()[1] > 0, 20)
            print("First alert audio after group end: %.2f s" % (monotonic() - ended))
            lab.until(lambda: alert()[1] >= 9)
            lab.mobile.send("H")
            lab.until(lambda: lab.policy.state == "idle" and "ended" in lab.mobile.events)
        assert "connected" not in lab.mobile.events and not lab.station.uplink
        assert not lab.transmitting and not lab.queue


if __name__ == "__main__":
    isolated()
    check(False)
    check(True)
