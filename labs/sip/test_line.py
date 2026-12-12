# SPDX-License-Identifier: GPL-2.0-or-later
"""One binding, idle rejection, one armed echo, automatic return and renewal."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from line import Line
from subscriber import InboundPair


def check():
    with ExitStack() as stack:
        pair=InboundPair(stack,standby=True)
        pair.registrar.ttl=12
        root=Path(stack.enter_context(TemporaryDirectory()))
        line=Line(pair.radio,root)
        phone=pair.mobile
        def wait(test,seconds=12):
            until=monotonic()+seconds
            while not test():
                pair.registrar.pump()
                phone.pump()
                line.step()
                assert monotonic()<until,(phone.events,line.state)
                sleep(.005)
        def delay(seconds):
            end=monotonic()+seconds
            wait(lambda:monotonic()>end)
        wait(lambda:line.state=="standby" and "registered" in phone.events)
        pid=pair.radio.proc.pid
        def idle_call():
            phone.events.clear()
            phone.send("D")
            wait(lambda:"ended" in phone.events)
            assert "connected" not in phone.events and line.state=="standby"
            delay(.25)
        idle_call()
        line.arm()
        wait(lambda:line.state=="armed")
        phone.events.clear()
        phone.send("D")
        wait(lambda:line.session.state=="pin")
        delay(.9)
        for digit in (root/"code").read_text().strip():
            phone.send(digit)
            delay(.33)
        wait(lambda:line.state=="standby" and "ended" in phone.events)
        assert not (root/"code").exists()
        idle_call()
        wait(lambda:line.renewals>=1,21)
        assert pair.radio.proc.pid==pid and not pair.registrar.released
        assert "radio" in pair.registrar.registered
        print("Idle refusal, one shot, idle refusal, automatic renewal, same SIP process")
    assert pair.registrar.released=={"radio"}


if __name__=="__main__":
    check()
