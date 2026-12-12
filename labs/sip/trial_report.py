# SPDX-License-Identifier: GPL-2.0-or-later
"""Short, receive-only SIP trials. No recording, numbers, raw IDs or dial commands."""
from collections import deque
import json
from time import monotonic

from dmr_dashboard.recording_dmr import clear_lc
from dmr_dashboard.sip_plan import REPLY, RING_GROUP, HANGUP, END_ALL, DECLINE, PRESETS


class TrialReport:
    """Keep recent header observations separate from actual pickup decisions."""
    def __init__(self, runtime):
        self.runtime = runtime
        self.events = deque(maxlen=32)
        self.offers = {}
        self.last = None
        self.serial = 0
        self.written = -1
        self.next_write = 0

    def record(self, kind, slot, now, **details):
        self.serial += 1
        self.events.append(dict(n=self.serial, ms=int(now*1000), event=kind, slot=slot, **details))

    def offer(self, slot, now):
        self.offers[slot] = now
        self.record("prompt-sent",slot,now)

    def header(self, p, policy, now):
        if p.source not in policy.members:
            return
        try:
            lc = clear_lc(p.burst)
        except ValueError:
            return
        if lc != dict(source=p.source,target=p.target,private=p.private):
            return
        if not p.private:
            dest = "alert-group" if p.target == RING_GROUP else "other-group"
        elif p.target == REPLY:
            dest = "reply"
        elif p.target in (HANGUP,END_ALL,DECLINE):
            dest = "control"
        elif p.target in PRESETS:
            dest = "preset"
        else:
            dest = "other-private"
        self.record("ptt",p.slot,now,mode=dest,state=policy.state,
                    offered=now < policy.offered.get(p.slot,0),
                    after_ms=int(1000*(now-self.offers[p.slot])) if p.slot in self.offers else None)

    def update(self, policy, linked):
        now = monotonic()
        # Keep the last trial available for review until a new link starts.
        # Replace the snapshot before the guard publishes the new live state.
        if linked and (self.last is None or not self.last[2]):
            self.events.clear()
            self.offers.clear()
            self.next_write = 0
        status = (policy.state, policy.slot, linked)
        if self.last != status:
            self.last = status
            if policy.state == "idle":
                self.offers.clear()
            self.record(policy.state,policy.slot,now,linked=linked)
        if self.written != self.serial and now >= self.next_write:
            # Only the service user and root can read this short /run snapshot.
            tmp = self.runtime/".trial"
            tmp.write_text(json.dumps(dict(version=1,events=list(self.events)))+"\n",encoding="ascii")
            tmp.replace(self.runtime/"trial.json")
            self.written = self.serial
            self.next_write = now + .1
