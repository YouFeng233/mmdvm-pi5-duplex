# SPDX-License-Identifier: GPL-2.0-or-later
"""Closed lab call policy. No dial strings, keypad, DTMF or PSTN interface."""
from collections import deque
import struct

from dmr_dashboard.recording_dmr import parse, clear_lc, clear_emb
from dmr_dashboard.recording_audio import split_burst


class Bridge:
    """First valid answer wins. All speech after pickup is a private call.

    RF downlink is half duplex. Alert audio is locally generated and is
    independent of all unaccepted SIP media. Short control PTTs take effect
    on a valid terminator, never on a late-entry packet.
    """
    def __init__(self, owner, slot, contacts, hangup, *, mode="direct", group=None,
                 extensions=None, group_extension=None):
        self.extensions = dict(extensions or {})
        if (mode not in ("direct", "group", "ivr")
                or (mode == "group" and group is None)
                or (mode == "ivr" and not self.extensions)
                or any(not isinstance(k, str) or len(k)!=2 or not k.isascii() or not k.isdigit()
                       for k in self.extensions)):
            raise ValueError("Invalid inbound routing")
        self.members = frozenset([owner, *self.extensions.values()])
        ids = [*self.members, *contacts, hangup]
        if group is not None:
            ids.append(group)
        if len(set(ids)) != len(ids) or any(type(i) is not int or not 0 < i < 2**24 for i in ids):
            raise ValueError("Conflicting routing identifiers")
        if group_extension is not None:
            if (group is None or not isinstance(group_extension,str) or len(group_extension)!=2
                    or not group_extension.isascii() or not group_extension.isdigit()
                    or group_extension in self.extensions):
                raise ValueError("Invalid group extension")
            self.extensions[group_extension] = None
        self.mode, self.group = mode, group
        if (slot not in (1, 2) or not contacts or
                any(not isinstance(v, str) or not v for v in contacts.values()) or
                len(set(contacts.values())) != len(contacts)):
            raise ValueError("Conflicting local identifiers")
        self.owner, self.slot = owner, slot
        self.contacts, self.hangup = dict(contacts), hangup
        self.stop_ids = {hangup}
        self.seen = deque(maxlen=256)
        self.events = []
        self.reset()

    def reset(self):
        self.state = "idle"
        self.endpoint = self.alias = self.selected = None
        self.picked_up = False
        self.digits = ""
        self.deadline = self.next_alert = self.quiet_until = 0
        self.downlink = False
        self.ptt = None

    def stop_audio(self):
        if self.downlink:
            self.events.append(("end_audio", self.alias))
            self.downlink = False

    def end(self, notify=True):
        self.stop_audio()
        if notify and self.endpoint is not None:
            self.events.append(("release", self.endpoint))
        self.events.append(("reset_media", None))
        self.reset()

    def ring(self, target, now):
        self.selected = target
        self.state, self.deadline = "ringing", now + 25
        self.next_alert = 0
        self.tick(now)

    def connect(self, now):
        self.state, self.deadline = "connected", now + 180
        self.quiet_until = now + .35
        self.events.append(("route", self.selected))

    def sip(self, endpoint, event, now, busy=False):
        self.tick(now)
        if event == "incoming":
            if (self.state != "idle" or busy or self.ptt or
                    endpoint not in self.contacts.values()):
                self.events.append(("reject", endpoint))
                return
            self.endpoint = endpoint
            self.alias = next(k for k,v in self.contacts.items() if v == endpoint)
            if self.mode == "ivr":
                self.state, self.deadline = "pickup", now+6
                self.events.append(("answer", endpoint))
            else:
                self.ring(None if self.mode == "group" else self.owner, now)
        elif endpoint == self.endpoint:
            if event in ("ended", "failed"):
                self.end(False)
            elif event == "connected" and self.state in ("originating", "answering"):
                self.connect(now)
            elif event == "connected" and self.state == "pickup":
                self.picked_up = True
                self.state, self.deadline = "extension", now+12
                self.events.append(("prompt", None))
            elif self.state == "extension" and event.startswith("digit:"):
                digit = event[6:]
                if len(digit)!=1 or digit not in "0123456789":
                    self.end()
                    return
                self.digits += digit
                if not any(ext.startswith(self.digits) for ext in self.extensions):
                    self.end()
                elif self.digits in self.extensions:
                    self.ring(self.extensions[self.digits], now)

    def tick(self, now):
        if self.ptt and now - self.last_seen > .55:
            self.ptt = None
            self.quiet_until = now + .35
        if self.downlink and now - self.last_loud > .24:
            self.stop_audio()
        if self.state != "idle" and now >= self.deadline:
            self.end()
        elif self.state == "ringing" and not self.ptt and now >= self.next_alert:
            self.events.append(("alert", (self.selected or self.group, self.selected is None)))
            self.next_alert = now + 4

    def rf(self, raw, now):
        self.tick(now)
        try:
            p = parse(raw)
        except ValueError:
            return
        if not (p.private and p.slot == self.slot and p.source in self.members and
                (self.selected is None or p.source == self.selected) and
                self.state not in ("extension", "pickup") and
                (p.target in self.contacts or p.target in self.stop_ids)):
            return
        key = (p.stream, p.target, p.source)
        if p.kind in ("header", "end"):
            try:
                lc = clear_lc(p.burst, p.kind == "end")
            except ValueError:
                if self.ptt == key:
                    self.ptt = None
                return
            if lc != dict(private=True, source=p.source, target=p.target):
                self.ptt = None
                return
        if p.kind == "header":
            if key in self.seen or self.ptt:
                return
            if self.state != "idle" and p.target != self.alias and p.target not in self.stop_ids:
                return
            self.seen.append(key)
            self.stop_audio()
            self.events.append(("silence", None))
            self.ptt, self.began, self.last_seen = key, now, now
            self.seq = p.sequence
            self.voice_count = 0
            return
        if self.ptt != key:
            return
        step = (p.sequence-self.seq) % 256
        if step == 0:
            return
        if step != 1 or p.kind not in ("voice", "end"):
            self.ptt = None
            self.quiet_until = now + .35
            return
        self.seq, self.last_seen = p.sequence, now
        if p.kind == "voice":
            if p.voice_index != self.voice_count % 6 or (p.voice_index and not clear_emb(p.burst)):
                self.ptt = None
                return
            self.voice_count += 1
            if self.state == "connected" and p.target == self.alias:
                self.events.append(("to_sip", split_burst(p.burst)))
            return
        self.ptt = None
        self.quiet_until = now + .35
        if not self.voice_count or now - self.began > 1.25:
            return
        if p.target in self.stop_ids:
            if self.state != "idle":
                self.end()
        elif self.state == "idle":
            self.selected = p.source
            self.alias, self.endpoint = p.target, self.contacts[p.target]
            self.state, self.deadline = "originating", now + 30
            self.events.append(("dial", self.endpoint))
        elif self.state == "ringing" and p.target == self.alias:
            self.selected = p.source
            if self.picked_up:
                self.connect(now)
            else:
                self.state, self.deadline = "answering", now + 6
                self.events.append(("answer", self.endpoint))

    def pcm(self, endpoint, frame, now):
        self.tick(now)
        if (endpoint != self.endpoint or self.state != "connected" or self.ptt or
                now < self.quiet_until or len(frame) != 320):
            return
        # Voice-controlled downlink. Drop the floor during the handset's PTT.
        if max(map(abs, struct.unpack("<160h", frame))) >= 550:
            self.last_loud = now
            self.downlink = True
        if self.downlink:
            self.events.append(("to_dmr", frame))
