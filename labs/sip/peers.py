# SPDX-License-Identifier: GPL-2.0-or-later
"""Isolated PJSIP fixture. No carrier IDs, public routes, devices or logs."""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import time

LOCAL = "127.0.0.1"
BUNDLE = Path(__file__).resolve().parents[2]/"sip-arm64"
LAB = BUNDLE if BUNDLE.is_dir() else Path("/lab")
CORE = Path("/usr/local/bin") if LAB == BUNDLE else Path("/core")
DECODER = (LAB if LAB == BUNDLE else Path("/decoder"))/"libdmr-audio.so"


def isolated():
    if not __debug__ or os.geteuid() == 0 or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Requires a non-root, loopback-only test container")
    if any(Path("/dev").glob("ttyAMA*")) or any(Path("/dev").glob("ttyUSB*")):
        raise RuntimeError("Physical devices must be hidden")


def digest(data):
    return hashlib.md5(data.encode("ascii"), usedforsecurity=False).hexdigest()


class Registrar:
    """Two fixture accounts only. Calls are direct. MD5 is for the no-SSL lab build."""
    users = {"radio", "mobile"}

    def other(self,data,addr):
        raise AssertionError("Expected REGISTER only")

    def __init__(self, stack, port=0):
        self.sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.sock.bind((LOCAL, port))
        self.sock.setblocking(False)
        self.port = self.sock.getsockname()[1]
        self.nonce = secrets.token_hex(16)
        self.registered = set()
        self.released = set()
        self.ttl = 300

    def pump(self):
        while True:
            try:
                data, addr = self.sock.recvfrom(8192)
            except BlockingIOError:
                return
            if data in (b"\r\n", b"\r\n\r\n"):
                continue  # NAT keepalive
            if not data.startswith(b"REGISTER "):
                self.other(data,addr)
                continue
            request, *lines = data.decode("ascii").split("\r\n")
            assert addr[0] == LOCAL and request.startswith("REGISTER sip:127.0.0.1:"), repr(request)
            hdr = {k.lower(): v.strip() for k, v in
                   (line.split(":", 1) for line in lines if ":" in line)}
            reply = [f"{k}: {hdr[k.lower()]}" for k in ("Via","From","To","Call-ID","CSeq")]
            if ";tag=" not in reply[2]:
                reply[2] += ";tag=lab"
            if "authorization" not in hdr:
                status = "401 Unauthorized"
                reply.append('WWW-Authenticate: Digest realm="local.invalid", nonce="' +
                             self.nonce + '", algorithm=MD5, qop="auth"')
            else:
                fields = {k: v.strip('"') for k, v in
                          re.findall(r'(\w+)=("[^"]+"|[^, ]+)', hdr["authorization"])}
                user = fields["username"]
                assert user in self.users and fields["realm"] == "local.invalid"
                assert fields["nonce"] == self.nonce and fields["uri"] == request.split()[1]
                assert fields["qop"] == "auth" and fields["algorithm"].upper() == "MD5"
                a1 = digest(f"{user}:local.invalid:isolated-test-fixture")
                a2 = digest("REGISTER:" + fields["uri"])
                expected = digest(":".join([a1, self.nonce, fields["nc"], fields["cnonce"], "auth", a2]))
                assert secrets.compare_digest(expected, fields["response"])
                status = "200 OK"
                expire = hdr.get("expires") == "0" or ";expires=0" in hdr["contact"]
                reply += ["Contact: " + hdr["contact"], "Expires: " + ("0" if expire else str(self.ttl))]
                if expire:
                    self.registered.remove(user)
                    self.released.add(user)
                else:
                    self.registered.add(user)
            reply += ["Content-Length: 0", "", ""]
            self.sock.sendto(("SIP/2.0 " + status + "\r\n" + "\r\n".join(reply)).encode("ascii"), addr)


class Endpoint:
    def __init__(self, stack, role, registrar, receive_test=False):
        self.role = role
        ports = (15060, 15062) if role == "radio" else (15062, 15066 if receive_test else 15060)
        self.ctl, commands = socket.socketpair(type=socket.SOCK_DGRAM)
        self.pcm, audio = socket.socketpair(type=socket.SOCK_DGRAM)
        stack.enter_context(self.ctl)
        stack.enter_context(self.pcm)
        self.ctl.setblocking(False)
        self.pcm.setblocking(False)
        with commands, audio:
            fds = (commands.fileno(), audio.fileno())
            self.proc = subprocess.Popen([str(LAB/"sip-peer"), *map(str, fds+ports),
                                          str(registrar.port), role], pass_fds=fds,
                                         stdout=subprocess.DEVNULL)
        stack.callback(self.close)
        self.events = []
        self.samples = []

    def send(self, cmd):
        assert (cmd in ("D", "A", "H", "Q") or
                self.role == "mobile" and len(cmd) == 1 and cmd in "0123456789")
        self.ctl.send(cmd.encode("ascii"))

    def feed(self, pcm):
        assert len(pcm) == 320
        self.pcm.send(pcm)

    def pump(self):
        assert self.proc.poll() is None, f"Endpoint exited: {self.proc.returncode}"
        for sock, target in ((self.ctl, self.events), (self.pcm, self.samples)):
            while True:
                try:
                    val = sock.recv(512)
                except BlockingIOError:
                    break
                if sock is self.ctl:
                    target.append(val.decode("ascii"))
                else:
                    assert len(val) == 320
                    target.append(val)

    def close(self):
        if self.proc.poll() is None:
            try:
                self.send("Q")
                self.proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()


class Pair:
    def __init__(self, stack):
        isolated()
        self.registrar = Registrar(stack)
        self.radio = Endpoint(stack, "radio", self.registrar)
        self.mobile = Endpoint(stack, "mobile", self.registrar)

    def pump(self):
        self.registrar.pump()
        self.radio.pump()
        self.mobile.pump()

    def wait(self, predicate, timeout=6):
        until = time.monotonic()+timeout
        while not predicate():
            self.pump()
            if time.monotonic() >= until:
                raise TimeoutError((self.registrar.registered,self.radio.events,self.mobile.events))
            time.sleep(.004)

    def registered(self):
        return self.registrar.registered == {"radio", "mobile"} and all(
            "registered" in ep.events for ep in (self.radio, self.mobile))


if __name__ == "__main__":
    from media import test_tone
    import struct
    with ExitStack() as stack:
        pair = Pair(stack)
        pair.wait(pair.registered)
        print("registered", sorted(pair.registrar.registered), flush=True)
        for origin, dest in ((pair.radio,pair.mobile),(pair.mobile,pair.radio)):
            for ep in (origin,dest):
                ep.events.clear()
                ep.samples.clear()
            origin.send("D")
            pair.wait(lambda: "incoming" in dest.events and "ringing" in origin.events)
            assert not dest.samples and not origin.samples
            dest.send("A")
            pair.wait(lambda: all("connected" in e.events and "media" in e.events
                                  for e in (origin,dest)))
            for i in range(45):
                origin.feed(test_tone(i,550))
                dest.feed(test_tone(i,880))
                pair.pump()
                time.sleep(.02)
            dest.send("H")
            pair.wait(lambda: "ended" in origin.events and "ended" in dest.events)
            for e in (origin, dest):
                peaks = [max(map(abs,struct.unpack("<160h",x))) for x in e.samples]
                print(e.events,len(peaks),sum(p>1000 for p in peaks),flush=True)
                assert sum(p>1000 for p in peaks)>=25
