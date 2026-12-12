# SPDX-License-Identifier: GPL-2.0-or-later
"""One short, local group reply on either slot selects the private return path."""
from dataclasses import dataclass

from bridge import Bridge
from dmr_dashboard.recording_dmr import clear_lc, clear_emb, parse

RING_GROUP = 20


@dataclass
class Candidate:
    key: tuple
    started: float
    seen: float
    sequence: int
    voice: int = 0


class Pickup(Bridge):
    """Inbound only. Never reinterpret a normal talkgroup transmission as a reply."""
    def __init__(self, owner, other, alias, hangup):
        super().__init__(owner, 2, {alias: "mobile"}, hangup, mode="group",
                         group=RING_GROUP, extensions={"21": owner, "22": other})

    def reset(self):
        super().reset()
        self.slot = None
        self.offered = {}
        self.pending = {}
        self.refresh = 0

    def offered_on(self, slot, now):
        # Arm only after sending a complete prompt to Host on this slot.
        if self.state == "ringing" and slot in (1, 2):
            self.offered[slot] = now + 3.0

    def tick(self, now):
        for slot, reply in list(self.pending.items()):
            if now - reply.seen > .55 or now - reply.started > 1.25:
                del self.pending[slot]
        if self.pending and self.next_alert <= now:
            self.next_alert = now + .25
        super().tick(now)
        if self.state == "connected":
            if self.ptt or self.downlink:
                self.refresh = now + 2
            elif now >= self.refresh:
                self.events.append(("private_cue", self.refresh == 0))
                self.refresh = now + 2

    def rf(self, raw, now):
        self.tick(now)
        if self.state == "connected":
            return super().rf(raw, now)
        if self.state != "ringing":
            return
        try:
            p = parse(raw)
        except ValueError:
            return
        if p.private or p.target != self.group or p.source not in self.members:
            return
        slot = p.slot
        key = (slot, p.source, p.stream)
        candidate = self.pending.get(slot)
        if p.kind in ("header", "end"):
            try:
                lc = clear_lc(p.burst, p.kind == "end")
            except ValueError:
                lc = None
            if lc != dict(private=False, source=p.source, target=self.group):
                if candidate and candidate.key == key:
                    del self.pending[slot]
                return
        if p.kind == "header":
            if candidate or key in self.seen or now >= self.offered.get(slot, 0):
                return
            self.seen.append(key)
            self.pending[slot] = Candidate(key, now, now, p.sequence)
            return
        if not candidate or key != candidate.key:
            return
        step = (p.sequence - candidate.sequence) % 256
        if step == 0:
            return
        if step == 1 and p.kind == "voice" and p.voice_index == candidate.voice % 6:
            if not p.voice_index or clear_emb(p.burst):
                candidate.voice += 1
                candidate.sequence, candidate.seen = p.sequence, now
                return
        del self.pending[slot]
        if step != 1 or p.kind != "end" or not 1 <= candidate.voice <= 20:
            return
        # First complete, valid reply wins, even if the other slot started earlier.
        self.selected, self.slot = p.source, slot
        self.state, self.deadline = "answering", now + 6
        self.pending.clear()
        self.offered.clear()
        self.events.extend([("silence", None), ("answer", self.endpoint)])
