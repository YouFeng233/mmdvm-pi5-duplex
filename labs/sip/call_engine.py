# SPDX-License-Identifier: GPL-2.0-or-later
"""Half-duplex call engine. No test station, public routes or dial strings."""
from collections import deque
from time import monotonic

from media import Decoder, Encoder, SILENCE, retry_tone, test_tone


class CallEngine:
    def __init__(self, stack, radio, phone, policy, prompt, encoder, decoder, dual):
        self.radio, self.phone, self.policy = radio, phone, policy
        self.signal = prompt
        self.retry = None
        self.contacts = getattr(radio, "contacts", None)
        self.encoder, self.decoder = encoder, decoder
        self.dual = dual
        self.renewals = 0
        self.online = True  # created only after registration
        stack.callback(self.close_codecs)
        self.transmitting = False
        self.queue = deque()
        self.parts = []
        self.enc = self.dec = None

    def close_codecs(self):
        # One callback for the entire service lifetime, not one per talk spurt.
        for codec in (self.enc, self.dec):
            if codec:
                codec.close()
        self.enc = self.dec = None

    def disconnect(self, now, *, sip_alive):
        # Discard queued control and PCM before allowing any restored link.
        if self.dual:
            self.phone.guard(now)
        self.policy.events.clear()
        self.policy.clock = now
        self.policy.end(notify=sip_alive)
        self.radio.events.clear()
        self.radio.samples.clear()
        self.dispatch()

    def service(self):
        """Run after polling the local DMR path and before accepting further media."""
        now = monotonic()
        if self.radio.proc.poll() is not None:
            if self.online:
                self.online = False
                self.disconnect(now,sip_alive=False)
            self.phone.uplink.clear()
            return
        self.radio.pump()
        if self.dual and self.phone.fault:
            self.phone.fault = False
            self.disconnect(now,sip_alive=True)
            return
        self.process(now)

    def flush(self):
        if self.transmitting:
            self.phone.end()
        self.transmitting = False
        self.queue.clear()
        self.parts.clear()
        if self.enc:
            self.enc.close()
            self.enc = None

    def dispatch(self):
        for action, value in self.policy.events:
            if action=="dial" and self.contacts:
                self.radio.dial_preset(value)
            elif action in ("dial", "answer", "release", "reject"):
                assert value == "mobile" or (self.contacts and value in self.contacts.aliases.values())
                self.radio.send({"dial":"D", "answer":"A", "release":"H", "reject":"H"}[action])
            elif action in ("silence", "reset_media"):
                self.flush()
                if self.dec:
                    self.dec.close()
                    self.dec = None
            elif action == "prompt":
                for i in range(18):
                    self.radio.feed(test_tone(i, 620))
            elif action == "route":
                self.flush()
                self.phone.route(value, False, self.policy.alias)
            elif action == "retry_cue":
                # Only the currently selected private route may receive this cue.
                if self.dual and self.policy.state == "connected" and not self.policy.ptt:
                    if self.retry is None:
                        from air_frames import encode
                        self.retry = encode(map(retry_tone,range(27)))
                    self.flush()
                    self.queue.extend(self.retry[i:i+27] for i in range(0,len(self.retry),27))
                    self.queue.append(None)
            elif action == "private_cue":
                if not self.transmitting and not self.queue:
                    # Short connect tone, then silent private bursts during long pauses.
                    cue = self.signal[:27*5] if value else SILENCE * 15
                    self.queue.extend(cue[i:i+27] for i in range(0, len(cue), 27))
                    self.queue.append(None)
            elif action == "alert":
                self.flush()
                self.phone.route(*value)
                self.queue.extend(self.signal[i:i+27] for i in range(0, len(self.signal), 27))
                self.queue.append(None)
            elif action == "to_sip":
                if not self.dec:
                    self.dec = Decoder(self.decoder)
                for air in value:
                    pcm, _ = self.dec.frame(air)
                    self.radio.feed(pcm)
            elif action == "to_dmr":
                if not self.enc:
                    self.enc = Encoder(self.encoder)
                self.parts.append(self.enc.frame(value))
                if len(self.parts) == 3:
                    self.queue.append(b"".join(self.parts))
                    self.parts.clear()
            elif action == "end_audio":
                if self.parts:
                    self.queue.append(b"".join(self.parts)+SILENCE*(3-len(self.parts)))
                    self.parts.clear()
                self.queue.append(None)
                if self.enc:
                    self.enc.close()
                    self.enc = None
            else:
                raise AssertionError(action)
        self.policy.events.clear()

    def process(self, now):
        # Preserve the speaker before SIP teardown clears selected/ptt.
        # A new PTT may fall back to the public contact while the handset
        # user still thinks the call is live. Leave normal releases alone.
        b = self.policy
        if (self.dual and b.state == "connected" and b.ptt and
                b.ptt[1] == b.alias and
                (now >= b.deadline or any(ev in ("ended","failed","blocked")
                                          for ev in self.radio.events))):
            self.phone.guard(now)
        endpoint = self.policy.endpoint if self.contacts else "mobile"
        for ev in self.radio.events:
            if self.dual:
                if ev in ("online", "renewed", "registered", "offline"):
                    self.online = ev != "offline"
                    self.renewals += int(ev == "renewed")
                    if not self.online:
                        self.disconnect(now,sip_alive=True)
                        return
                    continue
                if ev == "incoming":
                    endpoint = self.policy.contacts[self.policy.inbound]
                elif ev == "blocked":
                    ev = "failed"
            self.policy.sip(endpoint, ev, now, busy=not self.phone.up or not self.online)
        self.radio.events.clear()
        for raw in self.phone.uplink:
            if self.online and self.phone.up:
                self.policy.rf(raw, now)
        self.phone.uplink.clear()
        for pcm in self.radio.samples:
            self.policy.pcm(endpoint, pcm, now)
        self.radio.samples.clear()
        self.policy.tick(now)
        self.dispatch()
        if not self.queue:
            return
        if not self.transmitting:
            if self.queue[0] is None:
                self.queue.popleft()
                return
            self.phone.start()
            self.transmitting = True
            self.due = now+.06
        elif now >= self.due:
            audio = self.queue.popleft()
            if audio is None:
                self.phone.end()
                self.transmitting = False
            else:
                self.phone.voice(audio)
                self.due = max(now+.045, self.due+.06)
