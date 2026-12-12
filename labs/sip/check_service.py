# SPDX-License-Identifier: GPL-2.0-or-later
"""Black-box run of the standalone bridge. All devices and accounts are synthetic."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
from types import SimpleNamespace
import struct
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from air_frames import encode
from dmr_dashboard.sip_plan import PRESET_FILE, REPLY, RING_GROUP, HANGUP, PHONE
from dmr_dashboard.sip_route import HOST, GATEWAY, BRIDGE
from check_slot import public_call
from media import test_tone, ring
from peers import CORE, LAB, Endpoint, Registrar, isolated
from radio import OWNER, OTHER, STATION, Scenario, press, received


from contextlib import contextmanager

@contextmanager
def closing_lease(runtime):
    import os
    fd = os.open(runtime,os.O_RDONLY|os.O_DIRECTORY)
    try:
        yield fd
    finally:
        os.close(fd)


def run(*,profile_test=False,credentials=False,linked=False,inbound_only=False):
    isolated()
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(TemporaryDirectory()))
        if profile_test:
            from check_profile_bridge import LoopbackProxy, profile
            reg = LoopbackProxy(stack)
            login = "line-auth"
        else:
            reg = Registrar(stack,15068)
            login = "radio"
        reg.ttl = 18
        mobile = Endpoint(stack,"mobile",reg,receive_test=True)
        # Deliberately deny the former built-in owner. No synthetic identities
        # or modem control objects are imported by the child process.
        first, second = 1000021, STATION if profile_test else 1000022
        station = stack.enter_context(closing(Scenario(
            tmp/"station", CORE, None, LAB/"pty.so", False, sip_route=True)))
        specs = dict(station=STATION, members=[first,second], host=HOST,
                     gateway=GATEWAY, bridge=BRIDGE)
        cmd = [sys.executable,"-B","-u",str(Path(__file__).with_name("bridge_service.py"))]
        if linked:
            from check_linked import spawn
            assert profile_test and not credentials
            guard,child,runtime = spawn(stack,tmp,specs,profile(reg.port),outgoing=not inbound_only)
        elif credentials:
            from service_credentials import directories, inputs
            source,runtime = directories()
            assert profile_test and inputs(source)==(profile(reg.port),True)
            assert json.loads((source/"bridge.json").read_bytes())==specs
            assert json.loads((source/PRESET_FILE).read_bytes())=={str(PHONE):"0491570006"}
            child = subprocess.Popen([*cmd,"--credentials"],stdin=subprocess.DEVNULL)
        else:
            runtime = tmp
            (tmp/"bridge.json").write_text(json.dumps(specs))
            (tmp/PRESET_FILE).write_text(json.dumps({str(PHONE):"0491570006"}))
            cmd.append(str(tmp))
        if profile_test and not credentials and not linked:
            child = subprocess.Popen([*cmd,"--profile"],stdin=subprocess.PIPE)
            with child.stdin:
                child.stdin.write(profile(reg.port))
        elif not credentials and not linked:
            child = subprocess.Popen(cmd)
        state = runtime/"state"

        def until(predicate, timeout=7):
            deadline = monotonic()+timeout
            while not predicate():
                assert child.poll() is None, child.returncode
                if linked:
                    assert guard.poll() is None, guard.returncode
                assert monotonic() < deadline, (state.read_text() if state.exists() else "startup", mobile.events)
                station.pump(.004)
                reg.pump()
                mobile.pump()

        def wait(delay):
            end = monotonic()+delay
            until(lambda: monotonic() >= end,delay+3)

        def ready():
            return state.is_file() and state.read_text().strip()=="armed"

        def shutdown():
            if child.poll() is None:
                child.terminate()
                deadline = monotonic()+20
                while child.poll() is None and monotonic()<deadline:
                    reg.pump()
                    station.pump(.005)
                if child.poll() is None:
                    child.kill()
                    child.wait()

        stack.callback(shutdown)
        if linked:
            until(lambda: state.exists() and state.read_text().strip()=="standby",20)
            child.send_signal(signal.SIGUSR1)
            wait(.3)
            assert state.read_text().strip()=="standby"
            from dmr_dashboard.sip_panel import bridge_status
            from voice_link import RADIO,LINE
            import fcntl
            def panel():
                return bridge_status(runtime,tmp/RADIO,tmp/("creds-"+LINE)/"sip-policy",
                                     state.read_text().strip(),"paired")
            with closing_lease(runtime) as lease:
                fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
                child.send_signal(signal.SIGRTMIN)
                wait(1.6)
                assert state.read_text().strip()=="standby"
                assert not station.uplink and not reg.released
        until(lambda: station.registered and ready() and reg.registered=={"mobile",login},35)
        wait(.5)
        if linked:
            until(lambda:panel()["active"] is True)
            assert panel()["outbound"] == (not inbound_only)
            with closing_lease(runtime) as lease:
                try:
                    fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    raise AssertionError("Maintenance lock bypassed while armed")
            print("Maintenance excluded in both directions, panel confirmed paired plan")
        for user in (OWNER,OTHER):
            press(station,wait,PHONE,source=user,slot=1)
        assert ready() and not station.uplink and "incoming" not in mobile.events
        prompt = encode(map(ring,range(36)))
        alerts = [prompt[i:i+27] for i in range(0,len(prompt),27)]
        speech = encode(test_tone(i,440) for i in range(54))
        for slot, user in ((1,first),(2,second)):
            mobile.events.clear()
            station.board.clear()
            mobile.send("D")
            until(lambda:"ringing" in mobile.events)
            wait(1.6)
            for side in (1,2):
                assert received(station.board,alerts,RING_GROUP,True,REPLY,side)[1]>=9
            press(station,wait,RING_GROUP,kind="tg",slot=slot,source=OWNER)
            assert "connected" not in mobile.events
            press(station,wait,RING_GROUP,kind="tg",slot=slot,source=user)
            until(lambda:"connected" in mobile.events)
            wait(.9)
            assert received(station.board,[],user,False,REPLY,slot)[0]
            assert not received(station.board,[],user,False,REPLY,3-slot)[0]
            if linked:
                # Both radios are authorized, but only one owns this dialog.
                other = second if slot == 1 else first
                station.board.clear()
                mobile.samples.clear()
                for side in (3-slot, slot):
                    press(station,wait,REPLY,payload=speech,slot=side,source=other)
                    press(station,wait,HANGUP,slot=side,source=other)
                    assert "ended" not in mobile.events and not station.uplink
                    assert not received(station.board,[],other,False,REPLY,side)[0]
                    assert not received(station.board,[],RING_GROUP,True,REPLY,side)[0]
                assert not any(max(map(abs,struct.unpack("<160h",x)))>500 for x in mobile.samples)
                print("TS",slot,"second authorized member denied audio and hangup on both slots")
                # Anchor the owner's next turn to a fresh private cue, not
                # to the transmit timing of the competing radios.
                station.board.clear()
                until(lambda:received(station.board,[],user,False,REPLY,slot)[0])
                wait(.9)
            press(station,wait,HANGUP,slot=slot,source=OWNER)
            assert "ended" not in mobile.events
            mobile.samples.clear()
            press(station,wait,REPLY,payload=speech,slot=slot,source=user)
            wait(.45)
            assert sum(max(map(abs,struct.unpack("<160h",x)))>500 for x in mobile.samples)>=20
            press(station,wait,HANGUP,slot=slot,source=user)
            until(lambda:"ended" in mobile.events and ready())
            assert not station.uplink and not reg.released
            wait(1)
            print("TS",slot,"custom member accepted; former owner denied; no public frames")
        wait(8.1)
        mobile.events.clear()
        press(station,wait,PHONE,source=second,slot=2)
        if inbound_only:
            wait(1)
            assert ready() and not station.uplink and not reg.challenge.challenged
            assert "incoming" not in mobile.events
            print("No preset data in either process; both inbound calls passed and outbound rejected")
            shutdown()
            assert child.returncode==0 and reg.released=={login}
            return
        until(lambda:"incoming" in mobile.events)
        assert "recipient:first" in mobile.events
        if profile_test:
            assert len(reg.challenge.authenticated)==1
            assert reg.challenge.challenged==reg.challenge.authenticated
            print("Panel profile: distinct login, SIP domain, proxy and INVITE digest verified")
        mobile.send("A")
        until(lambda:"connected" in mobile.events)
        wait(.95)
        if profile_test:
            reg.transfer()
            until(lambda:reg.transfer_status is not None)
            assert reg.transfer_status==403, reg.transfer_status
            assert "ended" not in mobile.events and len(reg.challenge.challenged)==1
            mobile.samples.clear()
            press(station,wait,PHONE,payload=speech,source=second,slot=2)
            wait(.4)
            assert sum(max(map(abs,struct.unpack("<160h",x)))>500 for x in mobile.samples)>=20
            print("In-dialog REFER refused with 403; original private audio continues")
        mobile.send("H")
        until(lambda:ready() and "ended" in mobile.events)
        assert not station.uplink and not reg.released
        assert int((runtime/"renewals").read_text()) > 0
        # Exercise both directions on the unchanged recorder leg after hangup.
        wait(3.5)
        press(station,wait,91,payload=speech,source=first,slot=1,kind="tg")
        assert len(station.uplink) >= 5
        assert all(int.from_bytes(p[8:11],"big")==91 for p in station.uplink)
        station.uplink.clear()
        station.board.clear()
        public_call(SimpleNamespace(station=station,wait=wait),False,slot=2)
        wait(1.2)
        # Pause only the phone path. SIP stays registered, packet filtering stays on.
        child.send_signal(signal.SIGUSR2)
        until(lambda: state.read_text().strip()=="standby")
        wait(.3)
        mobile.events.clear()
        mobile.send("D")
        until(lambda:"ended" in mobile.events)
        assert not {"ringing","connected"}.intersection(mobile.events)
        mobile.events.clear()
        press(station,wait,PHONE,source=second,slot=1)
        press(station,wait,RING_GROUP,source=first,slot=2,kind="tg")
        assert not station.uplink and "incoming" not in mobile.events
        wait(3.5)
        press(station,wait,46001,payload=speech,source=second,slot=2,kind="tg")
        assert len(station.uplink) >= 5
        assert all(int.from_bytes(p[8:11],"big")==46001 for p in station.uplink)
        station.uplink.clear()
        station.board.clear()
        public_call(SimpleNamespace(station=station,wait=wait),False,slot=1)
        assert not reg.released
        child.send_signal(signal.SIGRTMIN if linked else signal.SIGUSR1)
        until(ready)
        mobile.events.clear()
        mobile.send("D")
        until(lambda:"ringing" in mobile.events)
        mobile.send("H")
        until(lambda:"ended" in mobile.events and ready())
        assert not station.uplink and not reg.released
        print("Paused phone rejected both directions; normal calls passed; resumed on one registration")
        if linked:
            # Loss of the radio process heartbeat must hang up the native line
            # even if its Unix socket is still open. No stale answer on resume.
            wait(2.5)
            mobile.events.clear()
            mobile.send("D")
            until(lambda:"ringing" in mobile.events)
            wait(1.65)
            press(station,wait,RING_GROUP,kind="tg",slot=2,source=second)
            until(lambda:"connected" in mobile.events)
            guard.send_signal(signal.SIGSTOP)
            try:
                until(lambda:"ended" in mobile.events and state.read_text().strip()=="standby")
                assert not reg.released and not station.uplink
            finally:
                guard.send_signal(signal.SIGCONT)
            until(ready,20)
            assert not reg.released and guard.poll() is None
            print("Stalled radio released the call; same SIP line recovered without stale media")
        shutdown()
        assert child.returncode==0 and reg.released=={login}
        assert state.read_text().strip()=="offline"
        # Neither endpoint has a direct public fallback when the bridge stops.
        def offline_wait(seconds):
            end = monotonic()+seconds
            while monotonic()<end:
                station.pump(.005)
                reg.pump()
                mobile.pump()
        press(station,offline_wait,PHONE,source=first,slot=1)
        press(station,offline_wait,RING_GROUP,source=second,slot=2,kind="tg")
        offline_wait(.5)
        assert not station.uplink
        if linked:
            press(station,offline_wait,91,source=first,slot=1,kind="tg",payload=speech)
            assert len(station.uplink)>=5 and guard.poll() is None
            assert all(int.from_bytes(p[8:11],"big")==91 for p in station.uplink)
            print("SIP process stopped, independent guard still protects and forwards public traffic")
        print("Ordinary RF and NET restored, no direct phone route after service shutdown")


if __name__ == "__main__":
    if sys.argv[1:] in (["--linked"],["--inbound"]):
        run(profile_test=True,linked=True,inbound_only=sys.argv[1]=="--inbound")
    elif sys.argv[1:]==["--credentials"]:
        run(profile_test=True,credentials=True)
    else:
        run()
