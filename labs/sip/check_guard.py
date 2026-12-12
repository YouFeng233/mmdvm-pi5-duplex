# SPDX-License-Identifier: GPL-2.0-or-later
"""Real guard process with a virtual board and no device or SIP access."""
from contextlib import ExitStack, closing, contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace

from check_slot import public_call
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.sip_plan import PHONE, RING_GROUP, END_ALL, REPLY
from dmr_dashboard.sip_route import HOST, BRIDGE, GATEWAY, MARKER
from peers import CORE, LAB, LOCAL, isolated
from radio import OWNER, OTHER, SILENCE, Scenario, press, templates


def wait_for(child, state, value):
    deadline = monotonic() + 6
    while not state.exists() or state.read_text().strip() != value:
        assert child.poll() is None and monotonic() < deadline, value
        sleep(.01)


@contextmanager
def guard(base):
    isolated()
    with TemporaryDirectory(dir=base) as name:
        directory = Path(name)
        source = directory/"fixture"
        source.mkdir(mode=0o700)
        marker = source/"sip-route-v1"
        marker.write_bytes(b"wrong\n")
        marker.chmod(0o600)
        args = [sys.executable, "-B", str(Path(__file__).with_name("route_guard.py"))]
        env = dict(os.environ, CREDENTIALS_DIRECTORY=str(source), RUNTIME_DIRECTORY=name)
        invalid = subprocess.run(args, env=env, timeout=5, capture_output=True)
        assert invalid.returncode and b"Invalid local routing marker" in invalid.stderr
        if os.environ.get("SIP_SUITE") == "guard":
            # A service-manager snapshot with just the synthetic route marker.
            env["CREDENTIALS_DIRECTORY"] = os.environ["CREDENTIALS_DIRECTORY"]
        else:
            marker.write_bytes(MARKER)
        child = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL)
        try:
            state = directory/"state"
            wait_for(child, state, "listening")
            yield child, state
            assert child.poll() is None
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)


def stream(slot, source, target, kind, token=b"TEST"):
    frames = templates(source,target,kind)
    for seq,(flags,idx) in enumerate(((0x21,0),(0x10,1),(0x22,-1))):
        ctrl = flags | (0x80 if slot == 2 else 0) | (0x40 if kind=="pc" else 0)
        yield (b"DMRD"+bytes([seq])+source.to_bytes(3,"big")+target.to_bytes(3,"big")
               +bytes(4)+bytes([ctrl])+token+frames[idx]+bytes(2))


def wire(tmp):
    with ExitStack() as stack:
        def endpoint(port):
            sock = stack.enter_context(socket.socket(socket.AF_INET,socket.SOCK_DGRAM))
            sock.bind((LOCAL,port))
            sock.settimeout(1)
            return sock

        host, gateway, unknown = endpoint(HOST), endpoint(GATEWAY), endpoint(0)
        via = (LOCAL,BRIDGE)
        def expect(dest, raw):
            assert dest.recvfrom(2048) == (raw,via)

        def quiet():
            for sock in (host,gateway):
                sock.settimeout(.15)
                try:
                    sock.recvfrom(2048)
                except TimeoutError:
                    pass
                else:
                    raise AssertionError("unexpected traffic")
                finally:
                    sock.settimeout(1)

        lanes = [(host,gateway),(gateway,host)]
        calls = [list(stream(1,OWNER,91,"tg")), list(stream(2,OTHER,OWNER,"pc"))]
        with guard(tmp) as (child,state):
            unknown.sendto(b"DMRP",via)
            host.sendto(b"DMRP",via)
            expect(gateway,b"DMRP")
            quiet()
            assert state.read_text().strip()=="listening"
            gateway.sendto(b"DMRP",via)
            expect(host,b"DMRP")
            wait_for(child,state,"peers")
            # Both directions and both slots use the same stream ID.
            for i in range(3):
                for src,_ in lanes:
                    for call in calls:
                        src.sendto(call[i],via)
                for _,dst in lanes:
                    for call in calls:
                        expect(dst,call[i])
            for src,_ in lanes:
                for slot in (1,2):
                    for target,kind in ((PHONE,"pc"),(RING_GROUP,"tg"),(END_ALL,"pc")):
                        for raw in stream(slot,OWNER,target,kind,target.to_bytes(4,"big")):
                            src.sendto(raw,via)
                    for raw in stream(slot,REPLY,OWNER,"pc"):
                        src.sendto(raw,via)
                for raw in (b"DMRA"+bytes(11),b"DMRG"+bytes(10),b"DMRP!",b"DMRT",
                            calls[0][0]+bytes(4096),*calls[0],*calls[1]):
                    src.sendto(raw,via)
            quiet()
            interrupted = list(stream(2,OWNER,91,"tg",b"OPEN"))
            for src,dst in lanes:
                src.sendto(interrupted[0],via)
                expect(dst,interrupted[0])
        # Stopped guard has no bypass. After restart even rewritten voice
        # and terminators have to wait for a new authorised stream.
        for src,_ in lanes:
            src.sendto(calls[0][0],via)
        quiet()
        with guard(tmp):
            for src,_ in lanes:
                for call in [*calls,interrupted]:
                    for raw in call[1:]:
                        src.sendto(raw,via)
            quiet()
            for raw in stream(1,OWNER,91,"tg",b"NEXT"):
                host.sendto(raw,via)
                expect(gateway,raw)
        print("Guard: four simultaneous paths byte-exact, no orphan, metadata or reserved packets")


def native(tmp):
    with closing(Scenario(tmp/"station", CORE, None, LAB/"pty.so", False, sip_route=True)) as station:
        wait = station.pump
        with guard(tmp):
            deadline = monotonic()+30
            while not station.registered:
                assert monotonic()<deadline
                wait(.02)
            wait(.6)
            for slot in (1,2):
                press(station,wait,PHONE,slot=slot)
                press(station,wait,RING_GROUP,slot=slot,kind="tg")
                press(station,wait,END_ALL,slot=slot)
            assert not station.uplink
        press(station,wait,PHONE,slot=1)
        press(station,wait,91,slot=2,kind="tg")
        assert not station.uplink
        with guard(tmp):
            wait(3.5)
            for slot,target in ((1,91),(2,46001)):
                press(station,wait,target,slot=slot,kind="tg",payload=SILENCE*18)
                result = list(map(parse,station.uplink))
                assert len(result)>=5 and all((p.slot,p.target)==(slot,target) for p in result), result[:1]
                station.uplink.clear()
            wait(4)
            for slot in (1,2):
                station.board.clear()
                public_call(SimpleNamespace(station=station,wait=wait),False,slot=slot)
        print("Host + Gateway: no telephone uplink or bypass, normal TS1/TS2 audio restored both ways")


if __name__ == "__main__":
    isolated()
    with TemporaryDirectory() as root:
        wire(Path(root))
        native(Path(root))
