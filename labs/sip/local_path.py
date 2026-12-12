# SPDX-License-Identifier: GPL-2.0-or-later
"""Isolated Host <-> Gateway interposer for dual-slot phone tests. No physical devices."""
import re
import socket
from time import monotonic

from dmr_dashboard.recording_dmr import parse
from peers import LOCAL, isolated
from pickup import RING_GROUP
from radio import ALIAS, HANG, SECOND, OWNER, OTHER, STATION, templates


class LocalPath:
    def __init__(self, stack, policy):
        isolated()
        self.policy = policy
        self.sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.sock.bind((LOCAL, 0))
        self.sock.setblocking(False)
        self.up = False
        self.uplink = []
        self.audio = []
        self.busy = {1: 0, 2: 0}
        self.blocked = {}
        self.dropped = 0
        self.slots = ()
        self.stream = 0

    def transform(self, name, ini):
        # Both peers send here. No fallback route to the public master on failure.
        if name == "Host":
            self.host = (LOCAL, int(re.search(r"(?m)^LocalPort=(\d+)$", ini)[1]))
            self.gateway = (LOCAL, int(re.search(r"(?m)^GatewayPort=(\d+)$", ini)[1]))
            key, port = "GatewayPort", self.gateway[1]
        else:
            assert name == "Gateway" and f"LocalPort={self.gateway[1]}\n" in ini
            key, port = "RptPort", self.host[1]
        old = f"{key}={port}\n"
        assert ini.count(old) == 1
        return ini.replace(old, f"{key}={self.sock.getsockname()[1]}\n")

    def forward(self, raw, rf, now):
        if not raw.startswith(b"DMRD"):
            return True
        try:
            p = parse(raw)
        except ValueError:
            return False
        slot = p.slot
        reserved = p.target == RING_GROUP or ALIAS <= p.target <= SECOND
        if reserved or ALIAS <= p.source <= SECOND:
            if rf and self.up and (p.target == RING_GROUP or p.target in (ALIAS, SECOND, HANG)):
                self.uplink.append(raw)
            return False
        # Never let a prolonged pause hand a caller's next PTT to a public TG.
        # Block the entire stream, including trailing frames after SIP hangs up.
        session = self.policy
        if rf:
            if session.selected == p.source and session.state in ("originating", "answering", "connected"):
                # A handset that fell back to its public contact still owns the
                # floor. Do not race its next PTT with a silent return-path cue.
                session.refresh = now + 2
                session.quiet_until = now + .35
                self.blocked[slot] = p.stream
                self.dropped += 1
                return False
            if slot in self.blocked:
                if p.stream == self.blocked[slot] or p.kind != "header":
                    return False
                del self.blocked[slot]
        elif slot == session.slot:
            return False
        # New public traffic supersedes a ringing offer, including a partial
        # reply. Never let a late terminator answer on a now busy slot.
        if session.state == "ringing":
            session.offered.pop(slot, None)
            session.pending.pop(slot, None)
            if slot in self.slots:
                self.slots = tuple(s for s in self.slots if s != slot)
        self.busy[slot] = now + (.65 if p.kind == "end" else 2.0)
        return True

    def pump(self):
        while True:
            try:
                raw, addr = self.sock.recvfrom(4096)
            except BlockingIOError:
                return
            if addr not in (self.host, self.gateway):
                continue
            rf = addr == self.host
            if not rf:
                self.up = True
            if self.forward(raw, rf, monotonic()):
                self.sock.sendto(raw, self.gateway if rf else self.host)

    def route(self, dst, group, source=ALIAS):
        assert source in (ALIAS, SECOND)
        self.source = source
        assert (group and dst == RING_GROUP) or (not group and dst in (OWNER, OTHER))
        self.dst, self.group = dst, group
        self.frames = templates(source, dst, "tg" if group else "pc")

    def send(self, flags, payload):
        assert self.up and len(payload) == 33
        for slot in self.slots:
            control = flags | (0 if self.group else 0x40) | (0x80 if slot == 2 else 0)
            raw = (b"DMRD" + bytes([self.seq % 256]) + self.source.to_bytes(3, "big") +
                   self.dst.to_bytes(3, "big") + STATION.to_bytes(4, "big") +
                   bytes([control]) + (self.stream + slot).to_bytes(4, "little") + payload + bytes(2))
            self.sock.sendto(raw, self.host)
        self.seq += 1

    def start(self):
        self.stream += 2
        self.seq = 0
        now = monotonic()
        if self.group:
            self.slots = tuple(s for s in (1, 2) if self.busy[s] <= now)
        else:
            assert self.policy.state == "connected" and self.dst == self.policy.selected
            self.slots = (self.policy.slot,)
        self.send(0x21, self.frames[0])

    def voice(self, payload):
        from radio import burst
        index = (self.seq - 1) % 6
        if self.slots:
            self.audio.append(payload)
        self.send(index or 0x10, burst(self.frames[1+index], payload))

    def end(self):
        self.send(0x22, self.frames[-1])
        if self.group and self.seq >= 14:
            for slot in self.slots:
                self.policy.offered_on(slot, monotonic())
        self.slots = ()
