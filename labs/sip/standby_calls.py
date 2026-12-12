# SPDX-License-Identifier: GPL-2.0-or-later
"""Share a single standby subscriber with the dual-slot call engine."""
from time import monotonic

from peers import isolated


class StandbyCalls:
    def __init__(self, line, engine):
        endpoint = line.phone
        if getattr(endpoint,"linked",False) is True:
            from voice_link import RADIO, service
            service(RADIO)
        else:
            isolated()
        if (not (endpoint.fixture or endpoint.profile_bridge) or not endpoint.standby or not engine.dual
                or engine.radio is not endpoint or line.session or line.calls
                or engine.policy.state != "idle" or engine.policy.ptt):
            raise ValueError("Expected one idle standby subscriber")
        self.line = line
        self.engine = engine
        self.ready = False
        self.waiting = False
        self.retry = 0
        engine.phone.uplink.clear()

    def stop(self, now):
        e = self.engine
        alive = e.radio.proc.poll() is None
        if alive:
            e.radio.send("X")
            if "incoming" in e.radio.events and e.policy.endpoint is None:
                e.radio.send("H")
        self.ready = self.waiting = False
        self.retry = now + .25
        e.phone.fault = False
        e.online = self.line.online
        e.disconnect(now, sip_alive=alive)

    def step(self):
        # Line has already drained the control socket and handled registration.
        now = monotonic()
        e = self.engine
        p = e.policy
        events = e.radio.events
        if not self.line.online or not e.phone.up or e.phone.fault or "offline" in events:
            unexpected = "incoming" in events or "armed" in events
            if self.ready or self.waiting or e.phone.fault or p.state != "idle" or unexpected:
                self.stop(now)
            e.phone.uplink.clear()
            e.radio.samples.clear()
            events.clear()
            self.line.publish("offline" if not self.line.online else "standby")
            return
        e.online = True
        # A valid arm ACK grants one call only. Never pass a stale PTT or
        # incoming invite through while waiting for the next acknowledgement.
        if "armed" in events and p.state == "idle" and self.waiting:
            self.ready, self.waiting = True, False
        if p.state == "idle" and not self.ready:
            if "incoming" in events:
                e.radio.send("H")
            e.phone.uplink.clear()
            e.radio.samples.clear()
            events.clear()
        else:
            # INVITE and CANCEL can arrive in a single pump. The native arm
            # was consumed even when the policy has already returned to idle.
            consumed = "incoming" in events
            e.process(now)
            if consumed:
                self.ready = False
                self.retry = 0
        if p.state != "idle":
            self.ready = self.waiting = False
            self.retry = 0
            self.line.publish("in-call")
        elif self.ready:
            self.line.publish("armed")
        else:
            if now >= self.retry:
                e.radio.send("E")
                self.waiting = True
                self.retry = now + .5
            self.line.publish("arming")
