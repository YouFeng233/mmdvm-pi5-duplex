# SPDX-License-Identifier: GPL-2.0-or-later
"""Isolated Host <-> Gateway interposer for dual-slot phone tests. No physical devices."""
import re
import socket
from time import monotonic

from dmr_dashboard.recording_dmr import parse
from peers import LOCAL, isolated
from pickup import RING_GROUP
from air_frames import burst, templates
from dmr_dashboard.sip_plan import PRESETS, REPLY, DECLINE, HANGUP, END_ALL
from dmr_dashboard.sip_route import block_stream, reserved


class Link:
    """Both local peers must be live in the same generation."""
    timeout = 16.0

    def __init__(self):
        self.generation = 0
        self.seen = {}
        self.peers = ()

    def lost(self):
        if self.seen:
            self.generation += 1
            self.seen.clear()

    def check(self, now):
        if (any(now - t >= self.timeout for t in self.seen.values())
                or any(proc.poll() is not None for proc in self.peers)):
            self.lost()
        return len(self.seen) == 2

    def watch(self, peers):
        if tuple(peers) != self.peers:
            self.lost()
            self.peers = tuple(peers)

    def ping(self, host, now):
        self.check(now)
        if not any(proc.poll() is not None for proc in self.peers):
            self.seen[host] = now


class PeerPorts:
    """Keep Host and Gateway pointed at the same local intermediary."""
    def __init__(self, port):
        self.port = port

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
        return ini.replace(old, f"{key}={self.port}\n")


class LocalPath(PeerPorts):
    def __init__(self, stack, policy, station_id, *, port=0, capture=False):
        isolated()
        self.policy = policy
        self.sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.sock.bind((LOCAL, port))
        super().__init__(self.sock.getsockname()[1])
        self.station_id = station_id
        self.sock.setblocking(False)
        self.link = Link()
        self.up = False
        self.fault = False
        self.hold = {}
        self.uplink = []
        self.audio = [] if capture else None
        self.busy = {1: 0, 2: 0}
        self.blocked = {}
        self.cut = set()
        self.dropped = 0
        self.slots = ()
        self.stream = 0

    def guard(self, now):
        # On abnormal termination the next PTT may still be intended for
        # the telephone. A separate, unaffected handset keeps its public path.
        if self.policy.selected is not None:
            self.hold[self.policy.selected] = now + 8
        self.uplink.clear()

    def check_link(self, now):
        ready = self.link.check(now)
        if self.up and not ready:
            self.fault = True
            self.guard(now)
            self.slots = ()
        self.up = ready

    def forward(self, raw, rf, now):
        if not raw.startswith(b"DMRD"):
            return True
        try:
            p = parse(raw)
        except ValueError:
            return False
        slot = p.slot
        key = (rf,slot,p.stream)
        self.blocked = {k:until for k,until in self.blocked.items() if now < until}
        held = block_stream(self.blocked,p,rf,now)
        if reserved(p):
            # A reordered tail or a changed outer address cannot turn a
            # telephone stream into ordinary traffic on the same path.
            if rf and self.up and p.target == RING_GROUP:
                self.policy.missed_reply(p,now)
            if rf and self.up and (p.target in (RING_GROUP, REPLY, DECLINE, HANGUP, END_ALL) or p.target in PRESETS):
                self.uplink.append(raw)
            return False
        # Never let a prolonged pause hand a caller's next PTT to a public TG.
        # Block the entire stream, including trailing frames after SIP hangs up.
        session = self.policy
        if rf:
            active = session.selected == p.source and session.state in ("originating","answering","connected")
            if active or now < self.hold.get(p.source,0):
                # A handset that fell back to its public contact still owns the
                # floor. Do not race its next PTT with a silent return-path cue.
                if active:
                    session.refresh = now + 2
                    session.quiet_until = now + .35
                    session.missed_reply(p,now)
                self.blocked[key] = now + 12
                self.cut.add(slot)
                self.dropped += 1
                return False
        if held:
            return False
        if rf:
            if slot in self.cut:
                if p.kind != "header":
                    return False
                self.cut.remove(slot)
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
        self.check_link(monotonic())
        for _ in range(128):
            try:
                raw, addr = self.sock.recvfrom(4096)
            except BlockingIOError:
                return
            if addr not in (self.host, self.gateway):
                continue
            rf = addr == self.host
            now = monotonic()
            if raw == b"DMRP":
                self.link.ping(rf, now)
                self.check_link(now)
            if self.forward(raw, rf, now):
                self.sock.sendto(raw, self.gateway if rf else self.host)

    def route(self, dst, group, source=REPLY):
        assert source == REPLY or source in PRESETS
        self.source = source
        assert (group and dst == RING_GROUP) or (not group and dst in self.policy.members)
        self.dst, self.group = dst, group
        self.frames = templates(source, dst, "tg" if group else "pc")

    def send(self, flags, payload):
        assert self.up and len(payload) == 33
        for slot in self.slots:
            control = flags | (0 if self.group else 0x40) | (0x80 if slot == 2 else 0)
            raw = (b"DMRD" + bytes([self.seq % 256]) + self.source.to_bytes(3, "big") +
                   self.dst.to_bytes(3, "big") + self.station_id.to_bytes(4, "big") +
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
        index = (self.seq - 1) % 6
        if self.slots and self.audio is not None:
            self.audio.append(payload)
        self.send(index or 0x10, burst(self.frames[1+index], payload))

    def end(self):
        if not self.up:
            self.slots = ()
            return
        self.send(0x22, self.frames[-1])
        if self.group and self.seq >= 14:
            for slot in self.slots:
                self.policy.offered_on(slot, monotonic())
        self.slots = ()
