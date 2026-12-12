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
from radio import ALIAS, HANG, OWNER, OTHER, GROUP, Phone, Scenario, encode, press, received, templates


class Lab:
    def __init__(self, stack, pair=Pair):
        self.pair = pair(stack)
        self.pair.wait(self.pair.registered)
        self.radio, self.mobile = self.pair.radio, self.pair.mobile
        self.phone = Phone(stack)
        self.policy = Bridge(OWNER, 2, {ALIAS: "mobile"}, HANG)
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
        print("Two SIP registrations, modem, Host, Gateway, two lab masters ready")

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
            if action in ("dial", "answer", "release", "reject"):
                assert value == "mobile"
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
                self.phone.route(value, False)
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
        for ev in self.radio.events:
            self.policy.sip("mobile", ev, now, busy=not self.phone.up)
        self.radio.events.clear()
        for raw in self.phone.uplink:
            self.policy.rf(raw, now)
        self.phone.uplink.clear()
        for pcm in self.radio.samples:
            self.policy.pcm("mobile", pcm, now)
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

    def check_downlink(self, name, minimum, target=OWNER, group=False):
        headers, matches = received(self.station.board, self.phone.audio, target, group)
        if not group:
            assert not received(self.station.board, self.phone.audio, GROUP, True)[0]
        print(name, "headers", headers, "matched modem bursts", matches, "of", len(self.phone.audio))
        assert headers and matches >= minimum
        self.station.board.clear()
        self.phone.audio.clear()

    def call(self, incoming):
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
            press(self.station, self.wait)
            self.until(lambda: "incoming" in self.mobile.events)
            assert not self.mobile.samples and self.policy.state == "originating"
            self.mobile.send("A")
        self.until(lambda: self.policy.state == "connected" and "connected" in self.mobile.events)
        self.wait(.5)
        self.mobile.samples.clear()
        press(self.station, self.wait, payload=self.speech)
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
        self.check_downlink("SIP to RF", 12)
        if incoming:
            self.mobile.send("H")
        else:
            press(self.station, self.wait, HANG)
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
            for target in (ALIAS, HANG):
                press(self.station, self.wait, target, slot=slot)
            press(self.station, self.wait, GROUP, slot=slot, kind="tg")
        self.wait(.6)
        assert not self.station.uplink, "reserved traffic leaked on local master outage"
        print("offline phone master, reserved private traffic on TS1 and TS2 reached master 1: 0")


if __name__ == "__main__":
    from subscriber import InboundPair
    with ExitStack() as stack:
        Lab(stack).call(False)
    with ExitStack() as stack:
        print("Inbound calls via subscriber, no outgoing API")
        Lab(stack, InboundPair).run()
