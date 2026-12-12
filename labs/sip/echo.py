# SPDX-License-Identifier: GPL-2.0-or-later
"""One authenticated, RAM-only round trip. No radio connection or outgoing SIP."""
from collections import deque
from contextlib import ExitStack, closing
import os
import secrets
import signal
import sys
from time import monotonic, sleep

from media import Encoder, Decoder, test_tone, split_burst
from peers import LAB, DECODER
from radio import burst, templates, ALIAS, OWNER
from subscriber import Subscriber

SECONDS = 3
COUNT = SECONDS*50


class Echo:
    def __init__(self, line, pin):
        self.line, self.pin = line, pin
        self.digits = ""
        self.state = "idle"
        self.limit = monotonic()+260
        self.send_at = 0
        self.queue = deque()
        self.frames = []
        self.parts = []
        self.masks = templates(ALIAS, OWNER)[1:7]
        self.enc = None
        self.total = 0

    def clear(self):
        self.frames.clear()
        self.parts.clear()
        self.queue.clear()
        if self.enc:
            self.enc.close()
            self.enc = None

    def close(self):
        self.clear()
        self.state = "done"

    def stop(self):
        if self.state not in ("done","ending","idle"):
            self.line.send("H")
        self.clear()
        self.state = "ending"
        self.limit = monotonic()+3

    def digit(self, digit, now):
        if self.state!="pin":
            return
        self.digits += digit
        if len(self.digits)<len(self.pin):
            return
        if not secrets.compare_digest(self.pin,self.digits):
            self.stop()
            return
        self.queue.clear()
        self.queue.extend(test_tone(i,880) for i in range(16))
        self.state = "start"
        self.send_at = now
        self.limit = now+15

    def step(self):
        now = monotonic()
        for event in self.line.events:
            if event=="incoming" and self.state=="idle":
                self.line.send("A")
                self.state = "answer"
                self.limit = now+6
            elif event=="connected" and self.state=="answer":
                self.queue.extend(test_tone(i,520) if i<9 or i>=16 else bytes(320)
                                  for i in range(25))
                self.state = "pin"
                self.send_at = now+.25
                self.limit = now+18
                print("echo=waiting",flush=True)
            elif event.startswith("digit:"):
                self.digit(event[6:],now)
            elif event in ("ended","failed"):
                self.close()
                break
        self.line.events.clear()
        if now>=self.limit:
            if self.state in ("idle","ending"):
                self.close()
            else:
                self.stop()
        if self.state=="record":
            for pcm in self.line.samples:
                self.parts.append(self.enc.frame(pcm))
                if len(self.parts)==3:
                    self.frames.append(burst(self.masks[len(self.frames)%6],b"".join(self.parts)))
                    self.parts.clear()
                if len(self.frames)==COUNT//3:
                    self.total=len(self.frames)
                    self.enc.close()
                    self.enc=None
                    self.state="play"
                    self.queue.extend(test_tone(i,640) for i in range(8))
                    self.queue.extend([bytes(320)]*8)
                    with Decoder(DECODER) as dec:
                        for frame in self.frames:
                            for ambe in split_burst(frame):
                                self.queue.append(dec.frame(ambe)[0])
                    self.frames.clear()
                    self.send_at=monotonic()
                    print("echo=play",flush=True)
                    break
        self.line.samples.clear()
        if self.queue and now>=self.send_at:
            self.line.feed(self.queue.popleft())
            self.send_at=max(now+.010,self.send_at+.020)
            if not self.queue:
                if self.state=="start":
                    self.state="settle"
                    self.send_at=now+.15
                elif self.state=="play":
                    self.state="drain"
                    self.send_at=now+.8
        elif self.state=="settle" and now>=self.send_at:
            self.enc=Encoder(LAB/"air.so")
            self.state="record"
            print("echo=capture",flush=True)
        elif self.state=="drain" and now>=self.send_at:
            self.stop()


def run():
    if not __debug__ or os.geteuid()==0 or sys.argv[1:]!=["--receive-once"]:
        raise SystemExit(2)
    account = sys.stdin.buffer.readline(64)+sys.stdin.buffer.readline(256)
    if account.count(b"\n")!=2:
        raise SystemExit(2)
    done = False
    def finish(*args):
        nonlocal done
        done = True
    signal.signal(signal.SIGTERM,finish)
    with ExitStack() as stack:
        line=Subscriber(stack,account=account)
        del account
        pin=f"{secrets.randbelow(10000):04d}"
        echo=stack.enter_context(closing(Echo(line,pin)))
        while not done and echo.state!="done" and line.proc.poll() is None:
            line.pump()
            if "registered" in line.events:
                print("challenge="+pin,flush=True)
            echo.step()
            sleep(.004)


if __name__=="__main__":
    run()
