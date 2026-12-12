# SPDX-License-Identifier: GPL-2.0-or-later
"""Local DMR voice filter. No SIP, subscriber database, device or frame generator."""
import os
import socket
from time import monotonic

from dmr_dashboard.recording_dmr import clear_lc, parse
from dmr_dashboard.sip_route import BRIDGE, GATEWAY, HOST, MARKER, block_stream
from service_credentials import credential, directories

LOOP = "127.0.0.1"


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


def control(raw, rf):
    # DMRA and DMRG lack a slot, destination and stream. They cannot be
    # attributed to a public call. No trunking or arbitrary side channels.
    return raw == b"DMRP" or (not rf and raw == b"DMRB")


class PublicVoice:
    """Accept only addressed voice streams opened here by a verified header."""
    limit = 512

    def __init__(self):
        self.active = {}
        self.blocked = {}
        self.pause_until = 0

    def deny(self, p, rf, now):
        lane = rf, p.slot
        key = (*lane, p.stream)
        if self.active.get(lane, (None,))[0] == p.stream:
            self.active.pop(lane)
        self.blocked[key] = now + 12
        if len(self.blocked) > self.limit:
            self.blocked = {k:v for k,v in self.blocked.items() if v > now}
            if len(self.blocked) > self.limit:
                # Never evict a still protected stream to make room.
                self.pause_until = now + 12
                self.active.clear()
                self.blocked.clear()
        return False

    def allow(self, p, rf, now):
        # Keep tracking telephone streams even during overload recovery.
        if block_stream(self.blocked, p, rf, now):
            return self.deny(p, rf, now)
        if now < self.pause_until:
            return False
        lane = rf, p.slot
        address = p.source, p.target, p.private
        if p.kind in ("header", "end"):
            try:
                lc = clear_lc(p.burst, terminator=p.kind == "end")
            except ValueError:
                return self.deny(p, rf, now)
            if (lc["source"], lc["target"], lc["private"]) != address:
                return self.deny(p, rf, now)
        elif p.kind != "voice":
            return self.deny(p, rf, now)
        stream, previous, expires = self.active.get(lane, (None, None, 0))
        if stream == p.stream and previous != address:
            return self.deny(p, rf, now)
        if p.kind != "header" and (p.stream != stream or now >= expires):
            return self.deny(p, rf, now)
        if p.kind == "end":
            del self.active[lane]
        else:
            self.active[lane] = p.stream, address, now + 2
        return True


def run():
    if os.geteuid() == 0:
        raise RuntimeError("Expected a non-root service user")
    source, runtime = directories()
    if credential(source, "sip-route-v1", 32) != MARKER:
        raise ValueError("Invalid local routing marker")
    state = runtime/"state"
    state.unlink(missing_ok=True)
    gate, link = PublicVoice(), Link()
    host, gateway = (LOOP, HOST), (LOOP, GATEWAY)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((LOOP, BRIDGE))
        sock.settimeout(.5)
        previous = None
        while True:
            status = "peers" if link.check(monotonic()) else "listening"
            if status != previous:
                temp = runtime/"state.tmp"
                temp.write_text(status+"\n", encoding="ascii")
                temp.replace(state)
                previous = status
            try:
                # One extra byte prevents silently accepting a truncated packet.
                raw, peer = sock.recvfrom(56)
            except TimeoutError:
                continue
            if peer not in (host, gateway):
                continue
            rf = peer == host
            now = monotonic()
            if raw == b"DMRP":
                link.ping(rf, now)
            elif not control(raw, rf):
                try:
                    packet = parse(raw)
                except ValueError:
                    continue
                if not gate.allow(packet, rf, now):
                    continue
            sock.sendto(raw, gateway if rf else host)


if __name__ == "__main__":
    run()
