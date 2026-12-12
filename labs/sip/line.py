# SPDX-License-Identifier: GPL-2.0-or-later
"""Single standby subscriber. The installed entry point only arms echo."""
from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import signal
from time import monotonic, sleep

from subscriber import Subscriber


class Line:
    def __init__(self, endpoint, directory):
        self.phone = endpoint
        self.directory = directory
        self.online = False
        self.renewals = 0
        self.calls = None
        self.session = None
        self.state = None
        self.publish("starting")

    def publish(self,state):
        if state!=self.state:
            path=self.directory/"state"
            tmp=self.directory/".state"
            tmp.write_text(state+"\n")
            tmp.replace(path)
            self.state=state
            print("line="+state,flush=True)

    def attach(self, engine):
        from standby_calls import StandbyCalls
        self.calls = StandbyCalls(self, engine)

    def arm(self):
        if not self.online or self.session or self.calls:
            return
        from echo import Echo
        code=f"{secrets.randbelow(10000):04d}"
        self.session=Echo(self.phone,code)
        self.phone.send("E")
        self.publish("arming")

    def cancel(self):
        if self.calls:
            self.calls.stop(monotonic())
            self.calls = None
        if self.session:
            self.phone.send("X")
            if self.session.state not in ("idle","done","ending"):
                self.phone.send("H")
            self.session.close()
            self.session=None
        (self.directory/"code").unlink(missing_ok=True)
        self.publish("standby" if self.online else "offline")

    def step(self):
        if self.calls and self.phone.proc.poll() is not None:
            self.online = False
            self.calls.step()
            return
        self.phone.pump()
        for e in self.phone.events:
            if e in ("registered","online","renewed"):
                self.online=True
                if e=="renewed":
                    self.renewals+=1
                    (self.directory/"renewals").write_text(str(self.renewals)+"\n")
                if self.session is None and not self.calls:
                    self.publish("standby")
            elif e=="offline":
                self.online=False
                if not self.calls:
                    self.cancel()
            elif self.calls:
                continue
            elif e=="armed" and self.session:
                (self.directory/"code").write_text(self.session.pin+"\n")
                self.publish("armed")
            elif e=="incoming":
                if self.session is None:
                    self.phone.send("H")
                else:
                    self.publish("in-call")
        if self.calls:
            self.calls.step()
        elif self.session:
            self.session.step()
            if self.session.state=="done":
                self.cancel()
            elif self.session.state not in ("idle","answer","pin"):
                (self.directory/"code").unlink(missing_ok=True)
        else:
            self.phone.samples.clear()
            self.phone.events.clear()


def run():
    if os.geteuid()==0 or not __debug__:
        raise SystemExit(2)
    os.umask(0o077)
    directory=Path(os.environ["RUNTIME_DIRECTORY"])
    account=Path(os.environ["CREDENTIALS_DIRECTORY"])/"sip-line"
    stop=arm=cancel=False
    def notify(signum,frame):
        nonlocal stop,arm,cancel
        if signum==signal.SIGUSR1:
            arm=True
        elif signum==signal.SIGUSR2:
            cancel=True
        else:
            stop=True
    for sig in (signal.SIGUSR1,signal.SIGUSR2,signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,notify)
    with ExitStack() as stack:
        endpoint=Subscriber(stack,account=account.read_bytes(),standby=True)
        line=Line(endpoint,directory)
        while not stop:
            line.step()
            if cancel:
                cancel=arm=False
                line.cancel()
            if arm:
                arm=False
                line.arm()
            sleep(.005 if line.session else .1)
        line.cancel()


if __name__=="__main__":
    run()
