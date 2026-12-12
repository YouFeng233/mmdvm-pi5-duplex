# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real receive-only menu via a loopback PJSIP caller."""
from contextlib import ExitStack
import struct
import subprocess
import time

from peers import Registrar, Endpoint, LAB, isolated


def exercise():
    isolated()
    with ExitStack() as stack:
        reg = Registrar(stack, 15068)
        caller = Endpoint(stack, "mobile", reg, receive_test=True)
        proc = subprocess.Popen([str(LAB/"subscriber"), "--fixture-ivr"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        def pump(seconds):
            until = time.monotonic()+seconds
            while time.monotonic()<until:
                reg.pump()
                caller.pump()
                time.sleep(.005)
        def tone(seconds):
            caller.samples.clear()
            pump(seconds)
            return sum(max(map(abs,struct.unpack("<160h",s)))>1000 for s in caller.samples)
        try:
            proc.stdin.write(b"radio\nisolated-test-fixture\n")
            proc.stdin.close()
            for _ in range(120):
                pump(.05)
                if len(reg.registered)==2:
                    break
            assert len(reg.registered)==2
            pump(.35)
            caller.send("D")
            assert tone(1.8)>10 and "connected" in caller.events, caller.events
            for digit, count in (("1",1), ("2",2), ("0",3)):
                caller.send("2")
                pump(.4)
                caller.send(digit)
                frames = tone(1.8)
                print("test extension 2"+digit, frames, "non-silent frames")
                assert 7*count<=frames<=16*count
            caller.send("H")
            pump(.5)
            proc.terminate()
            for _ in range(120):
                pump(.05)
                if proc.poll() is not None:
                    break
            assert proc.poll()==0 and reg.released=={"radio"}
            result = proc.stdout.read().decode().splitlines()
            assert [r for r in result if r.startswith("route=")]==[
                "route=first","route=second","route=group"], result
            print("menu OK, session ended, registration released")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__=="__main__":
    exercise()
