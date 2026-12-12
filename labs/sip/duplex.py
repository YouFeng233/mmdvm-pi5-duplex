# SPDX-License-Identifier: GPL-2.0-or-later
"""Run a bidirectional SIP/DMR call with the real Host and Gateway, offline."""
from collections import deque
from contextlib import ExitStack, closing
from pathlib import Path
import struct
import tempfile
from time import monotonic

from bridge import Bridge
from media import Decoder, Encoder, SILENCE, ring, test_tone
from peers import LAB, Pair, CORE, DECODER
from radio import ALIAS, SECOND, HANG, OWNER, OTHER, GROUP, Phone, Scenario, encode, press, received, templates


class Lab:
    def __init__(self, stack, pair=Pair, *, dual=False):
        self.pair = pair(stack)
        self.pair.wait(self.pair.registered)
        self.radio, self.mobile = self.pair.radio, self.pair.mobile
        self.contacts = getattr(self.radio,"contacts",None)
        self.policy = Bridge(OWNER, 2, self.contacts.aliases if self.contacts else {ALIAS:"mobile"},
                             HANG, extensions={"21": OWNER, "22": OTHER})
        if dual:
            from local_path import LocalPath
            from pickup import Pickup
            presets = self.contacts.aliases if self.contacts else {}
            if set(presets) - {ALIAS, SECOND}:
                raise ValueError("Unsupported private preset")
            self.policy = Pickup(OWNER, OTHER, ALIAS, HANG, presets)
            self.phone = LocalPath(stack, self.policy)
        else:
            self.phone = Phone(stack)
        self.dual = dual
        self.renewals = 0
        self.online = True
        self.stack = stack
        self.transmitting = False
        self.queue = deque()
        self.parts = []
        self.enc = self.dec = None
        self.signal = encode(map(ring, range(36)))
        self.speech = encode(test_tone(i, 440) for i in range(54))
        for src, dst in ((OWNER, ALIAS), (OWNER, HANG), (ALIAS, OWNER)):
            templates(src, dst)
        templates(OWNER, 91, "tg")
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.station = stack.enter_context(closing(Scenario(
            tmp / "station", CORE, None, LAB/"pty.so", False,
            config_transform=self.phone.transform)))
        self.until(lambda: self.phone.up and self.station.configured and self.station.registered, 25)
        self.wait(.5)
        print("Two SIP registrations, virtual modem, Host and Gateway ready")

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
                    self.dec = self.stack.enter_context(Decoder(DECODER))
                for air in value:
                    pcm, _ = self.dec.frame(air)
                    self.radio.feed(pcm)
            elif action == "to_dmr":
                if not self.enc:
                    self.enc = self.stack.enter_context(closing(Encoder(LAB/"air.so")))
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

    def step(self):
        self.station.pump(.004)
        self.phone.pump()
        self.pair.pump()
        now = monotonic()
        endpoint = self.policy.endpoint if self.contacts else "mobile"
        for ev in self.radio.events:
            if self.dual:
                if ev in ("online", "renewed", "registered", "offline"):
                    self.online = ev != "offline"
                    self.renewals += int(ev == "renewed")
                    if not self.online:
                        self.policy.end()
                    continue
                if ev == "incoming":
                    endpoint = self.policy.contacts[self.policy.inbound]
                elif ev == "blocked":
                    ev = "failed"
            self.policy.sip(endpoint, ev, now, busy=not self.phone.up or not self.online)
        self.radio.events.clear()
        for raw in self.phone.uplink:
            if self.online:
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

    def until(self, condition, timeout=6):
        end = monotonic()+timeout
        while not condition():
            if monotonic() >= end:
                raise TimeoutError((self.policy.state, self.mobile.events, self.phone.up,
                                    self.station.configured, self.station.registered))
            self.step()

    def wait(self, seconds):
        end = monotonic()+seconds
        self.until(lambda: monotonic() >= end, seconds+2)

    def check_downlink(self, name, minimum, target=OWNER, group=False, source=ALIAS):
        headers, matches = received(self.station.board, self.phone.audio, target, group, source)
        if not group:
            assert not received(self.station.board, self.phone.audio, GROUP, True)[0]
        print(name, "headers", headers, "matched modem bursts", matches, "of", len(self.phone.audio))
        assert headers and matches >= minimum
        self.station.board.clear()
        self.phone.audio.clear()

    def call(self, incoming, alias=ALIAS, caller=OWNER, recipient=None, slot=2):
        self.mobile.events.clear()
        self.mobile.samples.clear()
        self.station.board.clear()
        self.phone.audio.clear()
        if incoming:
            self.mobile.send("D")
            self.until(lambda: "ringing" in self.mobile.events and self.policy.state == "ringing")
            self.wait(1.7)
            assert "connected" not in self.mobile.events and not self.mobile.samples
            self.check_downlink("local ring before answer", 9)
            press(self.station, self.wait)
        else:
            press(self.station, self.wait, alias, source=caller, slot=slot)
            self.until(lambda: "incoming" in self.mobile.events)
            if recipient:
                assert [e for e in self.mobile.events if e.startswith("recipient:")]==["recipient:"+recipient]
                assert self.policy.selected==caller and self.policy.alias==alias
                print("SIP request URI verified for",recipient)
            assert not self.mobile.samples and self.policy.state == "originating"
            self.mobile.send("A")
        self.until(lambda: self.policy.state == "connected" and "connected" in self.mobile.events)
        self.wait(.85 if self.dual else .5)
        if self.dual:
            assert self.policy.slot == slot
            assert received(self.station.board, self.phone.audio, caller, source=alias, slot=slot)[1] >= 3
            self.phone.audio.clear()
        self.mobile.samples.clear()
        press(self.station, self.wait, alias, payload=self.speech, source=caller, slot=slot)
        self.wait(.4)
        count = sum(max(map(abs, struct.unpack("<160h", x))) > 500 for x in self.mobile.samples)
        print("incoming" if incoming else "outgoing", "RF to SIP non-silent 20 ms frames", count)
        assert count >= 20
        assert not self.phone.audio
        self.station.board.clear()
        for i in range(60):
            self.mobile.feed(test_tone(i, 730))
            self.wait(.019)
        self.wait(1.6)
        if self.dual:
            count = received(self.station.board,self.phone.audio,caller,source=alias,slot=slot)[1]
            assert count >= 12, count
            assert not received(self.station.board,self.phone.audio,caller,source=alias,slot=3-slot)[0]
            print("TS", slot, "private preset downlink bursts", count)
        else:
            self.check_downlink("SIP to RF", 12, caller, source=alias)
        if incoming:
            self.mobile.send("H")
        else:
            press(self.station, self.wait, HANG, source=caller, slot=slot)
        self.until(lambda: "ended" in self.mobile.events and self.policy.state == "idle")
        self.wait(.4)
        assert not self.station.uplink, "unexpected forwarding to the simulated public master"
        print("released by", "SIP" if incoming else "handset", "without private traffic on master 1")

    def incoming_route(self, mode):
        self.policy = Bridge(OWNER, 2, {ALIAS:"mobile"}, HANG, mode="ivr" if mode == "ivr-group" else mode,
                             group=GROUP, extensions={"21": OWNER, "22": OTHER}, group_extension="20")
        self.mobile.events.clear()
        self.mobile.samples.clear()
        self.station.board.clear()
        self.phone.audio.clear()
        self.mobile.send("D")
        if mode in ("ivr", "ivr-group"):
            self.until(lambda: self.policy.state == "extension" and "connected" in self.mobile.events)
            self.wait(.7)
            assert not self.phone.audio
            assert any(max(map(abs, struct.unpack("<160h", x)))>500 for x in self.mobile.samples)
            self.mobile.send("2")
            self.wait(.45)
            assert not self.phone.audio and self.policy.state == "extension"
            self.mobile.send("2" if mode == "ivr" else "0")
        self.until(lambda: self.policy.state == "ringing")
        self.wait(1.7)
        if mode in ("group", "ivr-group"):
            self.check_downlink("group alert", 9, GROUP, True)
            assert ("connected" in self.mobile.events) == (mode == "ivr-group")
        else:
            self.check_downlink("extension 22 alert", 9, OTHER)
            press(self.station, self.wait, source=OWNER)
            assert self.policy.state == "ringing"
        press(self.station, self.wait, source=OTHER)
        self.until(lambda: self.policy.state == "connected" and "connected" in self.mobile.events)
        assert self.policy.selected == OTHER
        self.wait(.45)
        press(self.station, self.wait, HANG, source=OWNER)
        assert self.policy.state == "connected" and self.policy.selected == OTHER
        self.station.board.clear()
        self.phone.audio.clear()
        for i in range(48):
            self.mobile.feed(test_tone(i, 710))
            self.wait(.019)
        self.wait(1.5)
        assert not received(self.station.board, self.phone.audio, OWNER)[0]
        self.check_downlink(mode+" private speech after pickup", 10, OTHER)
        self.mobile.send("H")
        self.until(lambda: "ended" in self.mobile.events and self.policy.state == "idle")
        self.wait(.5)
        assert not self.station.uplink

    def run(self):
        self.call(True)
        self.mobile.events.clear()
        self.mobile.send("D")
        self.until(lambda: self.policy.state == "ringing")
        self.wait(.27)
        self.mobile.send("H")
        self.until(lambda: "ended" in self.mobile.events and self.policy.state == "idle")
        self.wait(.7)
        assert not self.transmitting and not self.queue and "connected" not in self.mobile.events
        print("unanswered incoming call cancelled, alert stopped")
        self.incoming_route("ivr")
        self.incoming_route("group")
        self.incoming_route("ivr-group")
        press(self.station, self.wait, 91, slot=1, kind="tg")
        assert len(self.station.uplink) >= 3
        assert all(int.from_bytes(f[8:11],"big") == 91 and not f[15]&0xc0 for f in self.station.uplink)
        print("normal group 91 on TS1 reached master 1")
        self.station.uplink.clear()
        self.phone.offline()
        self.wait(.6)
        for slot in (1, 2):
            for target in (ALIAS, SECOND, HANG):
                press(self.station, self.wait, target, slot=slot)
            press(self.station, self.wait, GROUP, slot=slot, kind="tg")
        self.wait(.6)
        assert not self.station.uplink, "reserved traffic leaked on local master outage"
        print("offline phone master, reserved private traffic on TS1 and TS2 reached master 1: 0")


def presets():
    from presets import Contacts
    from subscriber import InboundPair
    # ACMA numbers for creative works, entirely inside the loopback namespace.
    book = Contacts([(SECOND, "+61491570156"), (ALIAS, "0491570006")],
                    reserved={OWNER,OTHER,HANG,GROUP})
    with ExitStack() as stack:
        lab = Lab(stack, lambda s: InboundPair(s,contacts=book))
        # Try a group and unauthorized RF source before any valid phone call.
        press(lab.station,lab.wait,ALIAS,kind="tg")
        press(lab.station,lab.wait,SECOND,slot=1)
        press(lab.station,lab.wait,ALIAS,source=1000003)
        assert lab.policy.state=="idle" and "incoming" not in lab.mobile.events
        assert not lab.station.uplink
        print("Wrong type, slot and source rejected, zero reserved frames on master 1")
        lab.call(False,ALIAS,OWNER,"first")
        lab.call(False,SECOND,OTHER,"second")


if __name__ == "__main__":
    from subscriber import InboundPair
    presets()
    with ExitStack() as stack:
        print("Inbound calls via subscriber, no outgoing API")
        Lab(stack, InboundPair).run()
