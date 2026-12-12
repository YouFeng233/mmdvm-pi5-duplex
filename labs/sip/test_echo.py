# SPDX-License-Identifier: GPL-2.0-or-later
from contextlib import ExitStack, closing
import struct
from time import monotonic, sleep

from echo import Echo
from media import test_tone
from subscriber import InboundPair


def check():
    with ExitStack() as stack:
        pair = InboundPair(stack)
        pair.wait(pair.registered)
        phone = pair.mobile
        def until(cond,timeout=7):
            end=monotonic()+timeout
            while not cond():
                pair.pump()
                session.step()
                if monotonic()>end:
                    raise TimeoutError((session.state,phone.events))
                sleep(.003)
        def wait(sec):
            t=monotonic()+sec
            until(lambda:monotonic()>=t)
        for digits in ("7910","7912"):
            session=stack.enter_context(closing(Echo(pair.radio,"7912")))
            phone.events.clear()
            phone.samples.clear()
            phone.send("D")
            until(lambda:session.state=="pin")
            wait(1)
            for digit in digits:
                phone.send(digit)
                wait(.34)
            if digits=="7910":
                until(lambda:session.state=="done")
                assert session.total==0 and not session.frames
                print("Wrong code disconnected before capture")
                wait(.4)
                continue
            until(lambda:session.state=="record")
            phone.samples.clear()
            start=monotonic()
            for i in range(115):
                phone.feed(test_tone(i,440 if i<55 else 780))
                until(lambda:monotonic()>=start+(i+1)*.02)
            until(lambda:session.state=="play")
            phone.samples.clear()
            until(lambda:session.state=="done")
            assert session.total==50 and not session.frames and not session.queue
            levels=[max(map(abs,struct.unpack("<160h",x))) for x in phone.samples]
            assert sum(x>400 for x in levels[22:120])>40
            print("50 DMR bursts, non-silent frames after prompt",sum(x>400 for x in levels[22:120]))
        try:
            pair.radio.send("D")
        except ValueError:
            print("Dial rejected on subscriber")
        else:
            raise AssertionError("Receive-only line must refuse dial requests")


if __name__=="__main__":
    check()
