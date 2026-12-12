# SPDX-License-Identifier: GPL-2.0-or-later
"""One isolated SIP registration, both directions, synthetic presets and handsets."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from check_pickup import check
from duplex import Lab
from peers import isolated
from pickup import RING_GROUP
from presets import Contacts
from radio import ALIAS, SECOND, OWNER, OTHER, HANG, press
from subscriber import InboundPair


def fixture(stack):
    # Synthetic dashboard snapshot. The live configuration is hidden by systemd.
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path/"sip-presets-v1.json").write_text('{"16000002":"+61491570156","16000001":"0491570006"}')
        book = Contacts.from_panel(path,reserved={OWNER, OTHER, HANG, RING_GROUP})
    pair = InboundPair(stack, standby=True, contacts=book)
    pair.registrar.ttl = 18
    return pair


def run():
    isolated()
    with ExitStack() as stack:
        lab = Lab(stack,fixture,dual=True)
        pid = lab.radio.proc.pid
        reg = lab.pair.registrar
        # A mistyped group, unrelated source or controller opcode cannot dial.
        press(lab.station,lab.wait,ALIAS,slot=1,kind="tg")
        press(lab.station,lab.wait,SECOND,slot=2,source=1000003)
        lab.radio.ctl.send(b"P\xff")
        lab.wait(.4)
        assert lab.policy.state == "idle" and "incoming" not in lab.mobile.events
        assert not lab.station.uplink
        for slot, caller, alias, recipient in ((1,OWNER,ALIAS,"first"),(2,OTHER,SECOND,"second")):
            lab.call(False,alias,caller,recipient,slot)
            assert not lab.policy.slot
            # Late private PTT must not place another call after either party ends.
            lab.mobile.events.clear()
            press(lab.station,lab.wait,alias,slot=slot,source=caller)
            assert lab.policy.state == "idle" and "incoming" not in lab.mobile.events
            check(lab,slot,caller)
            lab.station.uplink.clear()
            lab.mobile.events.clear()
            press(lab.station,lab.wait,ALIAS,slot=slot,source=caller)
            assert lab.policy.state == "idle" and "incoming" not in lab.mobile.events
            assert not lab.station.uplink and not reg.released
            if slot == 1:
                lab.wait(max(0,lab.policy.dial_after-monotonic())+.4)
        assert lab.renewals and lab.radio.proc.pid == pid and lab.radio.proc.poll() is None
        assert reg.registered == {"radio","mobile"}
        print("Two preset calls, two inbound pickups, renewals",lab.renewals,"same SIP process")
    assert reg.released == {"radio"}


if __name__ == "__main__":
    run()
