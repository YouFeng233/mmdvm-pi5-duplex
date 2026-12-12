# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the call engine next to the local filter, without SIP credentials or phone numbers."""
from contextlib import ExitStack
import os
import socket
import sys
from time import monotonic, sleep
from types import SimpleNamespace

from air_frames import encode
from call_engine import CallEngine
from line import Line
from local_path import LocalPath
from media import ring
from peers import LAB, DECODER, LOCAL
from pickup import Pickup
from trial_report import TrialReport
from voice_link import EVENTS, RADIO, LiveStatus, Settings, Wire, require


class Remote:
    """Subscriber interface over a credential-checked local sequenced socket."""
    standby = profile_bridge = True
    fixture = False

    def __init__(self, wire, aliases, linked):
        self.wire = wire
        self.linked = linked
        self.contacts = SimpleNamespace(aliases=aliases) if aliases else None
        self.events,self.samples = [],[]
        self.proc = self

    def poll(self):
        return None if self.wire.sock.fileno() >= 0 else 1

    def pump(self):
        for data in self.wire.read():
            if data[:1]==b"V" and len(data)==321:
                self.samples.append(data[1:])
            else:
                require(data[:1]==b"!")
                event = data[1:].decode("ascii")
                require(event in EVENTS)
                self.events.append(event)

    def send(self, cmd):
        require(cmd in ("E","X","A","H"))
        self.wire.send(cmd.encode("ascii"))

    def dial_preset(self, key):
        require(self.contacts)
        index = tuple(self.contacts.aliases.values()).index(key)
        self.wire.send(bytes((ord("P"),index)))

    def feed(self, pcm):
        require(len(pcm)==320)
        self.wire.send(b"V"+pcm)


class Mirror(Line):
    def publish(self, state):
        if self.state != state:
            self.phone.wire.send(b"S"+state.encode("ascii"))
            self.state = state


class EngineLink:
    def __init__(self, settings, path, listener):
        self.settings,self.path,self.listener = settings,path,listener
        self.expires = None
        self.prompt = encode(map(ring,range(36)))
        self.members = settings.cfg["members"]
        self.stack,self.wire,self.line = None,None,None

    def drop(self):
        path = self.path
        if self.wire:
            self.wire.sock.close()
        if self.stack:
            path.guard(monotonic())
            path.slots = ()
            self.stack.close()
        path.policy = Pickup(*self.members)
        path.uplink.clear()
        self.stack,self.wire,self.line = None,None,None

    def attach(self, hello):
        aliases,self.expires = self.settings.grant(hello)
        self.wire.send(self.settings.tag)
        phone = Remote(self.wire,aliases,not self.settings.test)
        self.stack = ExitStack()
        self.path.policy = Pickup(*self.members,presets=aliases,trial=self.path.trial)
        self.path.fault = False
        engine = CallEngine(self.stack,phone,self.path,self.path.policy,self.prompt,
                            LAB/"air.so",DECODER,True)
        self.line = Mirror(phone,self.settings.runtime)
        self.line.attach(engine)

    def step(self):
        try:
            if self.line:
                if self.expires is not None and (self.path.fault or monotonic() >= self.expires):
                    self.drop()
                    return
                self.line.step()
                return
            # No stale PTT may survive an offline or half-open channel.
            self.path.uplink.clear()
            if not self.wire:
                try:
                    sock,_ = self.listener.accept()
                except BlockingIOError:
                    return
                try:
                    self.wire = Wire(sock,self.settings)
                except Exception:
                    sock.close()
                    raise
            for packet in self.wire.read():
                self.attach(packet)
                break
        except (ValueError,OSError):
            # Do not take the public radio path down with the SIP process.
            self.drop()


def run(*, test=False):
    os.umask(0o077)
    settings = Settings(RADIO,test=test)
    cfg = settings.cfg
    with ExitStack() as stack:
        trial = TrialReport(settings.runtime) if settings.trial else None
        path = LocalPath(stack,Pickup(*cfg["members"]),cfg["station"],port=cfg["bridge"],
                         linked=not test,trial=trial)
        path.host,path.gateway = (LOCAL,cfg["host"]),(LOCAL,cfg["gateway"])
        listener = stack.enter_context(socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET))
        listener.bind(settings.address)
        listener.listen(1)
        listener.setblocking(False)
        pairing = EngineLink(settings,path,listener)
        live = LiveStatus(settings)
        stack.callback(pairing.drop)
        state = settings.runtime/"state"
        previous = None
        while True:
            path.pump()
            pairing.step()
            if trial:
                trial.update(path.policy,pairing.line is not None)
            live.publish(pairing.line is not None,pairing.expires,peers=path.up)
            status = "peers" if path.up else "listening"
            if status != previous:
                tmp = settings.runtime/"state.tmp"
                tmp.write_text(status+"\n")
                tmp.replace(state)
                previous = status
            sleep(.003)


if __name__ == "__main__":
    require(sys.argv[1:] in (["--service"],["--test"]))
    run(test=sys.argv[1]=="--test")
