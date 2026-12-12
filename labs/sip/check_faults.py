# SPDX-License-Identifier: GPL-2.0-or-later
"""Fault injection only into the processes created by the isolated scenario."""
from contextlib import ExitStack
import subprocess
from time import monotonic

from duplex import Lab
from media import test_tone
from peers import isolated
from pickup import RING_GROUP
from dmr_dashboard.sip_plan import REPLY
from radio import ALIAS, SECOND, OWNER, OTHER, HANG, press, received
from subscriber import InboundPair


def connect(lab, slot):
    lab.mobile.events.clear()
    lab.mobile.send("D")
    lab.until(lambda: slot in lab.policy.offered)
    lab.wait(.75)
    press(lab.station,lab.wait,RING_GROUP,slot=slot,kind="tg")
    lab.until(lambda: lab.policy.state == "connected" and "connected" in lab.mobile.events)
    lab.wait(.85)
    for i in range(20):
        lab.mobile.feed(test_tone(i,700))
        lab.wait(.018)
    lab.until(lambda: lab.transmitting and lab.policy.downlink)
    assert lab.enc and lab.policy.selected == OWNER


def released(lab):
    assert lab.policy.state == "idle" and lab.policy.slot is None
    assert not lab.queue and not lab.parts and not lab.transmitting
    assert not lab.policy.events and not lab.policy.pending and not lab.policy.offered
    assert not lab.phone.slots and not lab.phone.uplink
    assert lab.enc is None and lab.dec is None
    assert not lab.station.uplink
    assert lab.phone.hold[OWNER] > monotonic()


def no_replay(lab):
    lab.wait(.9)  # Let audio already sent to Host drain.
    lab.station.board.clear()
    lab.wait(2.4)
    for slot in (1,2):
        for target in (OWNER,OTHER,RING_GROUP):
            assert not received(lab.station.board,lab.phone.audio,target,target==RING_GROUP,source=REPLY,slot=slot)[0]
    assert not lab.station.uplink


def restart_gateway(lab):
    connect(lab,1)
    s = lab.station
    before = lab.phone.link.generation
    old = s.processes[1]
    assert old.args[0].endswith("/DMRGateway") and old.args[1] == str(s.root/"Gateway.ini")
    old.kill()
    old.wait(timeout=5)
    s.authenticated = s.registered = False
    s.processes[1] = subprocess.Popen(old.args,stdout=s.logs[1],stderr=subprocess.STDOUT)
    lab.step()
    assert lab.phone.link.generation != before and not lab.phone.up
    released(lab)
    lab.until(lambda: "ended" in lab.mobile.events)
    lab.until(lambda: lab.phone.up and s.registered,30)
    no_replay(lab)
    press(s,lab.wait,91,slot=1,kind="tg")
    assert len(s.uplink) >= 3 and all(int.from_bytes(f[8:11],"big")==91 for f in s.uplink)
    s.uplink.clear()
    print("Gateway replaced during speech: SIP ended, fresh peers, no replay, normal TG restored")


def lose_subscriber(lab):
    connect(lab,2)
    s = lab.station
    proc = lab.radio.proc
    lab.radio.send("Q")
    # End the isolated subscriber before the next engine poll.
    deadline = monotonic()+10
    while proc.poll() is None:
        assert monotonic() < deadline
        s.pump(.004)
        lab.pair.registrar.pump()
        lab.mobile.pump()
    assert proc.returncode == 0
    lab.step()
    assert not lab.online
    released(lab)
    dropped = lab.phone.dropped
    press(s,lab.wait,46001,slot=2,kind="tg",payload=lab.speech)
    assert lab.phone.dropped > dropped and not s.uplink
    no_replay(lab)
    for slot in (1,2):
        for dst in (ALIAS,SECOND,HANG,RING_GROUP):
            press(s,lab.wait,dst,slot=slot,kind="tg" if dst==RING_GROUP else "pc")
    assert not s.uplink and lab.policy.state=="idle"
    press(s,lab.wait,91,slot=1,kind="tg",source=OTHER)
    assert len(s.uplink)>=3 and all(int.from_bytes(f[8:11],"big")==91 for f in s.uplink)
    print("SIP exited during speech: stale public PTT and phone IDs blocked, unrelated TG forwarded")


if __name__ == "__main__":
    isolated()
    with ExitStack() as stack:
        lab = Lab(stack,InboundPair,dual=True)
        restart_gateway(lab)
        lose_subscriber(lab)
