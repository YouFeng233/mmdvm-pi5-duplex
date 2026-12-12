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

from dmr_dashboard.sip_plan import PRESETS
from dmr_dashboard.sip_route import MARKER, bridge_config
from service_credentials import credential, directories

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
    require(credential(source,"sip-policy",32) in (b"inbound-v1\n",b"presets-v1\n"))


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
        require(raw in (b"inbound-v1\n",b"presets-v1\n"))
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
        self.tag = b"DV1" + hashlib.sha256(raw+json.dumps(cfg,sort_keys=True).encode()).digest()
        if role == RADIO:
            require(not any(os.path.lexists(self.source/name)
                            for name in ("sip-line","sip-presets-v1.json")))

    def authenticate(self, sock):
        pid,uid,_ = struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        info = self.peer.lstat()
        require(stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o077
                and pid > 0 and uid == info.st_uid and uid != 0
                and (self.test or uid != os.geteuid()))

    def hello(self, aliases):
        indices = bytes(PRESETS.index(n) for n in aliases)
        require(len(set(indices)) == len(indices) and bool(indices) == self.outgoing)
        return self.tag + indices

    def decode(self, data):
        require(data.startswith(self.tag))
        indexes = data[len(self.tag):]
        require(bool(indexes) == self.outgoing and len(set(indexes)) == len(indexes)
                and all(i < len(PRESETS) for i in indexes))
        return {PRESETS[i]:"contact-"+str(n) for n,i in enumerate(indexes)}


class Wire:
    def __init__(self, sock, settings):
        settings.authenticate(sock)
        sock.setblocking(False)
        self.sock = sock
        self.last = monotonic()
        self.beat = 0

    def send(self, payload):
        require(0 < len(payload) <= 321)
        data = struct.pack("!d",monotonic()) + payload
        if self.sock.send(data) != len(data):
            raise ConnectionError("Partial voice packet")

    def read(self):
        now = monotonic()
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
