# SPDX-License-Identifier: GPL-2.0-or-later
"""Local, bounded audio and call control channel. No free-form dial or SIP strings."""
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import struct
from time import monotonic

from dmr_dashboard.sip_plan import PRESETS, fingerprint
from dmr_dashboard.sip_route import MARKER, bridge_config
from service_credentials import credential, directories

MODES = (b"inbound-v1\n", b"presets-v1\n", b"trial-v1\n")
TRIAL_SECONDS = 120
RADIO = "dmr-route-guard"
LINE = "dmr-sip-line"
EVENTS = frozenset(("armed","incoming","ended","connected","failed","blocked","media",
                    "registered","online","renewed","offline"))
STATES = frozenset(("starting","standby","offline","arming","armed","in-call"))


def require(value):
    if not value:
        raise ValueError("Invalid local voice link")


def service(role):
    """Production entry points require their own systemd credential snapshot."""
    source, runtime = directories()
    name = role
    if runtime == Path("/run")/(role+"-isolated"):
        from peers import isolated
        isolated()
        name += "-isolated"
    require(__debug__ and os.geteuid() and role in (RADIO,LINE)
            and runtime == Path("/run")/name
            and source == Path("/run/credentials")/(name+".service")
            and len(os.environ.get("INVOCATION_ID","")) == 32)
    require(credential(source,"sip-route-v1",32) == MARKER)
    require(credential(source,"sip-policy",32) in MODES)


class Settings:
    def __init__(self, role, *, test=False):
        if test:
            from peers import isolated
            isolated()
        else:
            service(role)
        self.test = test
        self.source, self.runtime = directories()
        suffix = "" if test or self.runtime.name == role else "-isolated"
        require(self.runtime.name == role+suffix and credential(self.source,"sip-route-v1",32) == MARKER)
        raw = credential(self.source,"sip-policy",32)
        require(raw in MODES)
        self.mode = raw.decode("ascii").strip()
        self.trial = raw == b"trial-v1\n"
        self.outgoing = raw == b"presets-v1\n"

        def unique(pairs):
            require(len(dict(pairs)) == len(pairs))
            return dict(pairs)
        cfg = json.loads(credential(self.source,"bridge.json",1024),object_pairs_hook=unique)
        require(type(cfg) is dict and cfg.get("members")
                and cfg == bridge_config(cfg.get("station"),cfg.get("members"))
                and all(type(cfg[k]) is int for k in ("host","bridge","gateway")))
        self.cfg = cfg
        self.peer = self.runtime.parent/((RADIO if role==LINE else LINE)+suffix)
        # Linux abstract sockets stay inside the current network namespace.
        self.address = b"\0dmr-voice-v1-" + hashlib.sha256(bytes(self.runtime.parent)).hexdigest()[:24].encode()
        self.plan = fingerprint()
        self.tag = b"DV2" + hashlib.sha256(self.plan.encode()+raw+json.dumps(cfg,sort_keys=True).encode()).digest()
        if role == RADIO:
            require(not any(os.path.lexists(self.source/name)
                            for name in ("sip-line","sip-presets-v1.json")))

    def authenticate(self, sock):
        pid,uid,_ = struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        info = self.peer.lstat()
        require(stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o077
                and pid > 0 and uid == info.st_uid and uid != 0
                and (self.test or uid != os.geteuid()))

    def hello(self, aliases, expires=None):
        if self.trial:
            require(not aliases and expires is not None and 0 < expires-monotonic() <= TRIAL_SECONDS)
            return self.tag + struct.pack("!d",expires)
        require(expires is None)
        indices = bytes(PRESETS.index(n) for n in aliases)
        require(len(set(indices)) == len(indices) and bool(indices) == self.outgoing)
        return self.tag + indices

    def grant(self, data):
        if not self.trial:
            return self.decode(data), None
        require(data.startswith(self.tag) and len(data) == len(self.tag)+8)
        expires, = struct.unpack("!d",data[len(self.tag):])
        require(0 < expires-monotonic() <= TRIAL_SECONDS)
        return {}, expires

    def decode(self, data):
        require(not self.trial)
        require(data.startswith(self.tag))
        indexes = data[len(self.tag):]
        require(bool(indexes) == self.outgoing and len(set(indexes)) == len(indexes)
                and all(i < len(PRESETS) for i in indexes))
        return {PRESETS[i]:"contact-"+str(n) for n,i in enumerate(indexes)}


class LiveStatus:
    """Short-lived reports for the authenticated, read-only panel."""
    def __init__(self, settings):
        self.settings = settings
        self.previous = None
        self.next_write = 0

    def publish(self, linked, expires=None, **extra):
        now = monotonic()
        values = dict(linked=linked, until=int(expires*1000) if linked and expires else 0, **extra)
        if self.previous == values and now < self.next_write:
            return
        s = self.settings
        report = dict(plan=s.plan,mode=s.mode,tag=s.tag[3:].hex(),ms=int(now*1000),**values)
        tmp = s.runtime/".voice"
        tmp.write_text(json.dumps(report)+"\n",encoding="ascii")
        tmp.replace(s.runtime/"voice.json")
        self.previous = values
        self.next_write = now+1


class Wire:
    def __init__(self, sock, settings):
        settings.authenticate(sock)
        sock.setblocking(False)
        self.sock = sock
        self.last = monotonic()
        self.beat = 0
        self.handshake_until = self.last + 1.5

    def send(self, payload):
        require(0 < len(payload) <= 321)
        data = struct.pack("!d",monotonic()) + payload
        if self.sock.send(data) != len(data):
            raise ConnectionError("Partial voice packet")

    def read(self):
        now = monotonic()
        if self.handshake_until is not None and now >= self.handshake_until:
            raise TimeoutError("Voice handshake expired")
        if now-self.last > 1.5:
            raise TimeoutError("Voice link expired")
        if now >= self.beat:
            self.send(b"K")
            self.beat = now + .25
        for _ in range(96):
            try:
                data = self.sock.recv(330)
            except BlockingIOError:
                return
            if not data:
                raise ConnectionError("Voice link closed")
            require(8 < len(data) <= 329)
            sent, = struct.unpack("!d",data[:8])
            self.last = monotonic()
            require(0 <= self.last-sent <= .75)
            if data[8:] != b"K":
                # Both roles validate this first payload before processing more.
                if self.handshake_until is not None and self.last >= self.handshake_until:
                    raise TimeoutError("Late voice handshake")
                self.handshake_until = None
                yield data[8:]


def command(phone, data):
    """Only the SIP process can resolve a preset to an actual destination."""
    if data in (b"A",b"H",b"X",b"E"):
        phone.send(data.decode("ascii"))
    elif data[:1]==b"P" and len(data)==2:
        require(phone.contacts and data[1] < len(phone.contacts.aliases))
        phone.dial_preset(tuple(phone.contacts.aliases.values())[data[1]])
    elif data[:1]==b"V" and len(data)==321:
        phone.feed(data[1:])
    else:
        raise ValueError("Unsupported voice command")
