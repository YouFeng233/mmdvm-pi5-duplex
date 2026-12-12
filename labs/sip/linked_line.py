# SPDX-License-Identifier: GPL-2.0-or-later
"""Standby SIP owner. A separate explicit arm joins the local voice service."""
from contextlib import ExitStack
import os
import fcntl
import signal
import socket
import sys
from time import monotonic, sleep

from dmr_dashboard.sip_plan import PRESET_FILE
from line import Line
from presets import Contacts
from service_credentials import credential, inputs
from subscriber import Subscriber
from voice_link import EVENTS, LINE, STATES, TRIAL_SECONDS, LiveStatus, Settings, Wire, command, require


class Link:
    def __init__(self, settings, endpoint):
        self.settings, self.phone = settings, endpoint
        self.line = Line(endpoint, settings.runtime)
        self.wire = None
        self.online = self.confirmed = False
        self.retry = 0
        self.lease = None

    def drop(self):
        wire,self.wire = self.wire,None
        self.confirmed = False
        self.retry = monotonic()+.6
        try:
            if wire:
                wire.sock.close()
                failed = False
                for command_name in ("X","H"):
                    try:
                        self.phone.send(command_name)
                    except OSError:
                        failed = True
                if failed:
                    # Never reuse an endpoint whose disarm or release was lost.
                    # The owning ExitStack waits for and reaps the subscriber.
                    self.online = False
                    self.phone.proc.terminate()
                    raise RuntimeError("Unable to release SIP control channel")
        finally:
            if self.lease is not None:
                os.close(self.lease)
                self.lease = None
            self.line.publish("standby" if self.online else "offline")

    def connect(self, expires):
        sock = socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        try:
            self.lease = os.open(self.settings.runtime,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            fcntl.flock(self.lease,fcntl.LOCK_SH|fcntl.LOCK_NB)
            sock.setblocking(False)
            sock.connect(self.settings.address)
            wire = Wire(sock,self.settings)
            book = self.phone.contacts
            wire.send(self.settings.hello(book.aliases if book else (), expires))
            self.wire = wire
        except Exception:
            sock.close()
            raise

    def step(self, enabled, expires=None):
        phone = self.phone
        phone.pump()
        try:
            for event in phone.events:
                if event in ("registered","online","renewed"):
                    self.online = True
                    if event == "renewed":
                        self.line.renewals += 1
                        (self.settings.runtime/"renewals").write_text(str(self.line.renewals)+"\n")
                    if not self.confirmed:
                        self.line.publish("standby")
                elif event == "offline":
                    self.online = False
                    self.drop()
                    return
            if not enabled and self.wire:
                self.drop()
            if self.confirmed:
                for event in phone.events:
                    if event in EVENTS:
                        self.wire.send(b"!" + event.encode("ascii"))
                for pcm in phone.samples:
                    self.wire.send(b"V"+pcm)
            elif "incoming" in phone.events:
                phone.send("H")
            if enabled and self.online and not self.wire and monotonic()>=self.retry:
                self.connect(expires)
            if not self.wire:
                return
            for data in self.wire.read():
                if not self.confirmed:
                    require(data == self.settings.tag)
                    self.confirmed = True
                    self.wire.send(b"!registered")
                elif data[:1] == b"S":
                    state = data[1:].decode("ascii")
                    require(state in STATES)
                    self.line.publish(state)
                else:
                    command(phone,data)
        except (ValueError, OSError):
            self.drop()
        finally:
            phone.events.clear()
            phone.samples.clear()


def run(*, test=False):
    os.umask(0o077)
    settings = Settings(LINE,test=test)
    account, outgoing = inputs(settings.source,trial=settings.trial)
    book = None
    if outgoing:
        credential(settings.source,PRESET_FILE,512)
        book = Contacts.from_panel(settings.source, reserved=set(settings.cfg["members"]))
    else:
        require(not os.path.lexists(settings.source/PRESET_FILE))
    stop = False
    disabled = (False,None)
    request = disabled

    def notify(sig, frame):
        nonlocal stop,request
        if sig in (signal.SIGTERM,signal.SIGINT):
            stop = True
        elif sig != signal.SIGRTMIN:
            # Legacy echo signals may disarm but must never arm this bridge.
            request = disabled
        elif not request[0]:
            request = (True,monotonic()+TRIAL_SECONDS if settings.trial else None)

    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGUSR1,signal.SIGUSR2,signal.SIGRTMIN):
        signal.signal(sig, notify)
    with ExitStack() as stack:
        endpoint = Subscriber(stack,account=account,standby=True,contacts=book,
                              profile_bridge=True,linked=not test)
        del account
        link = Link(settings,endpoint)
        live = LiveStatus(settings)
        try:
            while not stop:
                if endpoint.proc.poll() is not None:
                    raise RuntimeError("SIP subscriber stopped")
                # Read the flag and deadline together even if a signal arrives.
                enabled,expires = request
                if settings.trial and enabled and monotonic() >= expires:
                    request = disabled
                    enabled,expires = request
                attached = link.wire is not None
                link.step(enabled,expires)
                if settings.trial and attached and link.wire is None:
                    # Reconnection after a failed trial needs fresh authorization.
                    request = disabled
                live.publish(link.confirmed,expires,state=link.line.state)
                sleep(.003 if enabled else .04)
        finally:
            if endpoint.proc.poll() is None:
                link.drop()
            link.line.publish("offline")


if __name__ == "__main__":
    require(sys.argv[1:] in (["--service"],["--test"]))
    run(test=sys.argv[1]=="--test")
