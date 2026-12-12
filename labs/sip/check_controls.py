# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise control contacts over the isolated virtual modem and SIP pair."""
from contextlib import ExitStack
from time import monotonic

from check_combined import Lab, fixture
from dmr_dashboard.sip_plan import BASE, DECLINE, END_ALL, LAST, REPLY, RING_GROUP
from peers import isolated
from radio import OTHER, press


def run():
    isolated()
    with ExitStack() as stack:
        lab = Lab(stack, fixture, dual=True)
        pid = lab.radio.proc.pid
        peer, station = lab.mobile, lab.station

        def ring(slot):
            peer.events.clear()
            peer.send("D")
            lab.until(lambda: slot in lab.policy.offered)
            lab.wait(.75)

        def ended():
            lab.until(lambda: lab.policy.state == "idle" and "ended" in peer.events)
            lab.wait(1.1)
            assert not station.uplink and not lab.pair.registrar.released

        for slot, key in ((1, DECLINE), (2, END_ALL)):
            ring(slot)
            press(station, lab.wait, key, slot=slot)
            ended()
            assert "connected" not in peer.events
            print("Declined on TS", slot, key, flush=True)

        ring(2)
        press(station, lab.wait, RING_GROUP, slot=2, kind="tg")
        lab.until(lambda: lab.policy.state == "connected" and "connected" in peer.events)
        lab.wait(.85)
        press(station, lab.wait, END_ALL, slot=2, source=OTHER)
        assert lab.policy.state == "connected"
        press(station, lab.wait, END_ALL, slot=2)
        ended()
        lab.wait(max(0, lab.policy.dial_after - monotonic()) + .4)
        peer.events.clear()
        for key in (REPLY, BASE + 17, LAST):
            press(station, lab.wait, key, slot=1)
            assert lab.policy.state == "idle" and "incoming" not in peer.events
        assert not station.uplink and not lab.pair.registrar.released
        assert lab.radio.proc.pid == pid and lab.radio.proc.poll() is None
        print("Owner-only end all, still registered, idle reply and reserves inert")


if __name__ == "__main__":
    run()
