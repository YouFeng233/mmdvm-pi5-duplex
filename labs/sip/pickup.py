# SPDX-License-Identifier: GPL-2.0-or-later
"""A short reply to the alert group or its private source selects the return path."""
from dataclasses import dataclass

from bridge import Bridge
from dmr_dashboard.recording_dmr import clear_lc, clear_emb, parse

from dmr_dashboard.sip_plan import (DECLINE, END_ALL, HANGUP, PRESETS, REPLY, RING_GROUP, local)


@dataclass
class Candidate:
    key: tuple
    started: float
    seen: float
    sequence: int
    voice: int = 0


class Pickup(Bridge):
    """Only explicit private presets can originate calls, never a group reply."""
    def __init__(self, owner, other=None, presets=None, *, trial=None):
        self.trial = trial
        self.outgoing = frozenset(presets or {})
        extensions = {"21": owner}
        if other is not None:
            extensions["22"] = other
        if (self.outgoing - set(PRESETS) or owner == other or
                any(type(n) is not int or local(n) for n in extensions.values())):
            raise ValueError("Conflicting SIP assignment")
        self.inbound = REPLY
        self.dial_after = 0
        self.clock = 0
        routes = {REPLY: "mobile", **(presets or {})}
        super().__init__(owner, 2, routes, HANGUP, mode="group",
                         group=RING_GROUP, extensions=extensions)
        self.stop_ids.add(END_ALL)

    def reset(self):
        super().reset()
        self.slot = None
        self.offered = {}
        self.pending = {}
        self.refresh = 0
        self.retry_at = None

    def missed_reply(self, packet, now):
        # Block any queued downlink while the selected radio is transmitting
        # to a group. A private cue after release reopens the reply window.
        if (self.state != "connected" or packet.source != self.selected or
                packet.slot != self.slot or packet.private or self.ptt):
            return
        if self.retry_at is None:
            self.stop_audio()
            self.events.append(("silence", None))
        self.retry_at = now + (.35 if packet.kind == "end" else .65)
        self.quiet_until = self.retry_at
        self.refresh = now + 2

    def offered_on(self, slot, now):
        # Arm only after sending a complete prompt to Host on this slot.
        if self.state == "ringing" and slot in (1, 2):
            self.offered[slot] = now + 3.0

    def end(self, notify=True):
        # A delayed reply to private audio is not a new outbound call.
        if self.state != "idle":
            self.dial_after = self.clock + 8
        super().end(notify)

    def discard_candidate(self, slot, now, reason):
        del self.pending[slot]
        if self.trial is not None:
            self.trial.record(reason, slot, now)

    def tick(self, now):
        self.clock = now
        for slot, reply in list(self.pending.items()):
            if now - reply.seen > .55 or now - reply.started > 1.25:
                reason = "reply-timeout" if now - reply.seen > .55 else "reply-too-long"
                self.discard_candidate(slot, now, reason)
        if self.pending and self.next_alert <= now:
            self.next_alert = now + .25
        was_keyed = self.ptt is not None
        super().tick(now)
        if self.state == "idle" and was_keyed and not self.ptt:
            self.slot = None
        if self.state == "connected":
            if self.ptt:
                self.retry_at = None
            if self.retry_at is not None:
                if now >= self.retry_at:
                    self.events.append(("retry_cue", None))
                    self.retry_at = None
                    self.quiet_until = now + .75
                    self.refresh = now + 2
            elif self.ptt or self.downlink:
                self.refresh = now + 2
            elif now >= self.refresh:
                self.events.append(("private_cue", self.refresh == 0))
                self.refresh = now + 2

    def rf(self, raw, now):
        self.tick(now)
        if self.state == "connected":
            return super().rf(raw, now)
        try:
            p = parse(raw)
        except ValueError:
            return
        if self.state == "originating":
            if p.target in self.stop_ids:
                super().rf(raw, now)
            return
        if self.state == "idle":
            if (now < self.dial_after or not p.private or p.target not in self.outgoing
                    or p.source not in self.members):
                return
            if self.ptt is None and p.kind == "header":
                self.slot = p.slot
            super().rf(raw, now)
            if self.state == "idle" and self.ptt is None:
                self.slot = None
            return
        if self.state != "ringing":
            return
        reject = p.private and p.target in (DECLINE, END_ALL)
        # A radio may reply to the alert group or privately to its source.
        # Never infer acceptance from a PTT addressed to the normal talkgroup.
        answer = p.target == (self.inbound if p.private else self.group)
        if p.source not in self.members or not (reject or answer):
            return
        slot = p.slot
        key = (slot, p.source, p.stream, p.target)
        candidate = self.pending.get(slot)
        if p.kind in ("header", "end"):
            try:
                lc = clear_lc(p.burst, p.kind == "end")
            except ValueError:
                lc = None
            if lc != dict(private=p.private, source=p.source, target=p.target):
                if candidate and candidate.key == key:
                    self.discard_candidate(slot, now, "reply-invalid")
                return
        if p.kind == "header":
            # Repeated headers are normal. A different validated reply on
            # the same slot makes the old terminator unsafe to accept.
            if candidate and key != candidate.key and key not in self.seen:
                self.seen.append(key)
                self.discard_candidate(slot, now, "reply-collision")
                self.offered.pop(slot, None)
                return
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
        if step != 1 or p.kind != "end" or not 1 <= candidate.voice <= 20:
            self.discard_candidate(slot, now, "reply-invalid")
            return
        del self.pending[slot]
        if reject:
            self.end()
            return
        # First complete, valid reply wins, even if the other slot started earlier.
        # A repeated private pickup header must not open the speech path.
        self.seen.append((p.stream, p.target, p.source))
        self.selected, self.slot = p.source, slot
        self.state, self.deadline = "answering", now + 6
        self.pending.clear()
        self.offered.clear()
        self.events.extend([("silence", None), ("answer", self.endpoint)])
