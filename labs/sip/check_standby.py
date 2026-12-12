# SPDX-License-Identifier: GPL-2.0-or-later
"""One standby registration, disarm, cancel, gateway loss and recovered pickup."""
from contextlib import ExitStack
from time import monotonic

from check_combined import Lab, fixture
from check_faults import connect, released, restart_gateway
from check_pickup import check
from peers import isolated
from radio import ALIAS, OTHER, press


def run():
    isolated()
    with ExitStack() as stack:
        lab = Lab(stack, fixture, dual=True)
        line, peer = lab.line, lab.mobile
        pid = lab.radio.proc.pid

        def ready():
            lab.until(lambda: line.calls.ready and line.state == "armed")
            assert (line.directory/"state").read_text().strip() == "armed"
            assert not lab.transmitting and lab.policy.state == "idle"
            assert not lab.pair.registrar.released and lab.radio.proc.pid == pid

        def disabled():
            assert line.state == "standby" and not line.calls
            peer.events.clear()
            peer.send("D")
            lab.until(lambda: "ended" in peer.events)
            assert "connected" not in peer.events and "ringing" not in peer.events
            peer.events.clear()
            press(lab.station, lab.wait, ALIAS, slot=1)
            assert not lab.station.uplink and "incoming" not in peer.events
            # Native gate must also reject a valid selector without the arm ACK.
            lab.radio.dial_preset(lab.contacts.aliases[ALIAS])
            lab.pair.wait(lambda: "blocked" in lab.radio.events)
            lab.wait(.2)
            assert "incoming" not in peer.events

        ready()
        line.arm()
        assert not line.session and not (line.directory/"code").exists()
        line.cancel()
        lab.wait(.25)
        disabled()
        line.attach(lab)
        ready()
        # Let the SIP agents exchange INVITE and CANCEL without a policy tick.
        peer.events.clear()
        peer.send("D")
        lab.pair.wait(lambda: "incoming" in lab.radio.events and "ringing" in peer.events)
        peer.send("H")
        lab.pair.wait(lambda: "ended" in lab.radio.events and "ended" in peer.events)
        lab.step()
        assert "connected" not in peer.events and not lab.policy.offered and not lab.queue
        assert not line.calls.ready
        ready()
        print("Disarmed incoming and preset refused, same-batch cancellation rearmed")

        connect(lab, 2)
        assert line.state == "in-call"
        line.cancel()
        released(lab)
        lab.until(lambda: "ended" in peer.events)
        lab.wait(1)
        disabled()
        line.attach(lab)
        ready()
        restart_gateway(lab)
        ready()
        # Recovery probes TS1 with a public call. Respect the tail guard
        # before checking that both slots carry the next alert together.
        lab.until(lambda: max(lab.phone.busy.values()) < monotonic())
        lab.wait(.8)
        check(lab, 2, OTHER, private=True)
        ready()
        assert line.renewals and int((line.directory/"renewals").read_text()) == line.renewals
        assert lab.radio.proc.poll() is None and not line.session
        print("Same standby PID, renewals", line.renewals, "recovered private pickup")
    assert lab.pair.registrar.released == {"radio"}


if __name__ == "__main__":
    run()
