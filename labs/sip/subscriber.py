# SPDX-License-Identifier: GPL-2.0-or-later
"""Standby stays receive-only unless a separate bridge explicitly provisions presets."""
import socket
import subprocess
import time

from peers import Endpoint, LAB, Pair, Registrar, isolated


class Subscriber(Endpoint):
    def __init__(self, stack, registrar=None, account=None, standby=False, contacts=None, *, external_fixture=False, profile_bridge=False, linked=False):
        if sum((registrar is not None, account is not None, bool(external_fixture))) != 1:
            raise ValueError("Choose exactly one line type")
        self.fixture = registrar is not None or external_fixture
        self.profile_bridge = profile_bridge
        if linked:
            from voice_link import LINE, service
            service(LINE)
            if not profile_bridge:
                raise ValueError("Service requires a validated profile")
        elif profile_bridge:
            isolated()
        if profile_bridge:
            if (self.fixture or not standby or not isinstance(account,bytes) or
                    not account.startswith(b"profile-v1\n") or account.count(b"\n")!=8 or
                    not account.endswith(b"\n")):
                raise ValueError("Expected a single standby profile")
        if self.fixture:
            isolated()
            account = b"radio\nisolated-test-fixture\n"
        if contacts is not None:
            if not (self.fixture or profile_bridge):
                raise ValueError("Presets require an explicit duplex profile")
            account += contacts.provision()
        self.contacts = contacts
        self.standby = standby
        self.registrar = registrar
        self.role = "radio"
        self.events, self.samples = [], []
        self.ctl, commands = socket.socketpair(type=socket.SOCK_DGRAM)
        self.pcm, audio = socket.socketpair(type=socket.SOCK_DGRAM)
        stack.enter_context(self.ctl)
        stack.enter_context(self.pcm)
        self.ctl.setblocking(False)
        self.pcm.setblocking(False)
        with commands, audio:
            fds = (commands.fileno(),audio.fileno())
            mode = "--fixture-media" if self.fixture else "--receive-media"
            if contacts is not None:
                mode = "--fixture-presets"
            if standby and contacts is not None:
                mode = "--profile-duplex" if profile_bridge else "--fixture-duplex"
            elif standby:
                mode = "--fixture-standby" if self.fixture else "--standby"
            self.proc = subprocess.Popen([str(LAB/"subscriber"),mode,*map(str,fds)],
                                         pass_fds=fds, stdin=subprocess.PIPE)
        stack.callback(self.close)
        self.proc.stdin.write(account)
        self.proc.stdin.close()

    def dial_preset(self, key):
        if self.contacts is None:
            raise ValueError("No dial access")
        self.ctl.send(self.contacts.selector(key))

    def send(self, cmd):
        if self.standby and cmd in ("E","X"):
            self.ctl.send(cmd.encode("ascii"))
            return
        if cmd not in ("A","H","Q"):
            raise ValueError("Inbound only")
        super().send(cmd)

    def close(self):
        if self.proc.poll() is None:
            try:
                self.send("Q")
            except OSError:
                self.proc.terminate()
            deadline = time.monotonic()+16
            while self.proc.poll() is None and time.monotonic()<deadline:
                if self.registrar:
                    self.registrar.pump()
                time.sleep(.01)
        super().close()
        if self.proc.returncode:
            raise RuntimeError("Check line registration and release status")


class InboundPair(Pair):
    """Use the actual subscriber process and a private test registrar."""
    def __init__(self,stack,standby=False,contacts=None):
        isolated()
        self.registrar = Registrar(stack,15068)
        self.mobile = Endpoint(stack,"mobile",self.registrar,receive_test=True)
        self.radio = Subscriber(stack,registrar=self.registrar,standby=standby,contacts=contacts)
