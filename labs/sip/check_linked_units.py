# SPDX-License-Identifier: GPL-2.0-or-later
"""Three separate systemd users. Only the virtual modem namespace is shared."""
from contextlib import ExitStack, closing
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from dmr_dashboard.sip_plan import PHONE, PRESET_FILE, PRESETS, RING_GROUP, REPLY, HANGUP
from dmr_dashboard.sip_route import bridge_config
from peers import isolated
from voice_link import LINE, RADIO, TRIAL_SECONDS

BASE = Path(__file__).resolve().parents[2]
PEERS = "dmr-voice-peers"
FIRST, SECOND = 1000021, 1000999


def peer(trial, presets=False):
    isolated()
    from air_frames import encode
    from check_profile_bridge import LoopbackProxy
    from media import test_tone
    from peers import CORE, LAB, Endpoint
    from radio import Scenario, press, received
    from struct import unpack
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(TemporaryDirectory()))
        reg = LoopbackProxy(stack)
        reg.ttl = 18
        mobile = Endpoint(stack,"mobile",reg,receive_test=True)
        station = stack.enter_context(closing(Scenario(
            tmp/"station",CORE,None,LAB/"pty.so",False,sip_route=True)))
        runtime = Path(os.environ["RUNTIME_DIRECTORY"])

        def until(predicate, timeout=8):
            deadline = monotonic()+timeout
            while not predicate():
                assert monotonic()<deadline, mobile.events
                try:
                    station.pump(.004)
                except AssertionError:
                    for name,p in zip(("Host","Gateway"),station.processes):
                        if p.poll() is not None:
                            print(name,p.returncode,(station.root/(name+".log")).read_text(errors="replace")[-350:])
                    raise
                reg.pump()
                mobile.pump()

        def wait(seconds):
            deadline = monotonic()+seconds
            until(lambda:monotonic()>=deadline,seconds+2)

        def check_return_audio(slot,user,alias):
            from media import Decoder
            from peers import DECODER
            from radio import decode_for_check
            station.board.clear()
            for i in range(60):
                mobile.feed(test_tone(i,730))
                wait(.019)
            wait(1.6)
            active = False
            loud = 0
            with Decoder(DECODER) as decoder:
                for raw in station.board:
                    if raw[2] not in (0x18,0x1a):
                        continue
                    lc,voice = decode_for_check(raw[4:37])
                    if lc is not None:
                        assert raw[2] == (0x18 if slot==1 else 0x1a)
                        assert lc == dict(source=alias,target=user,private=True)
                        active = True
                    elif active and raw[2] == (0x18 if slot==1 else 0x1a):
                        for offset in (0,9,18):
                            samples,meta = decoder.frame(voice[offset:offset+9])
                            if not meta["erased"] and max(map(abs,unpack("<160h",samples)))>500:
                                loud += 1
            assert loud >= 30, (slot,loud)
            assert not station.uplink
            print("TS",slot,"decoded non-silent private return frames",loud,flush=True)

        (runtime/"proxy").touch()
        until(lambda:station.registered and reg.registered=={"line-auth","mobile"},30)
        until(lambda:(runtime/"armed").exists(),35)
        speech = encode(test_tone(i,440) for i in range(54))
        if trial:
            from types import SimpleNamespace
            from check_slot import public_call
            for side in (1,2):
                station.board.clear()
                public_call(SimpleNamespace(station=station,wait=wait),False,slot=side,blocked=True)
            wait(2.5)
        for slot,user in ((1,FIRST),(2,SECOND)):
            mobile.events.clear()
            station.board.clear()
            mobile.send("D")
            until(lambda:"ringing" in mobile.events)
            wait(1.7)
            for side in (1,2):
                assert received(station.board,[],RING_GROUP,True,REPLY,side)[0]
            if trial:
                # Exercise a real CPS failure mode. The reply may hit the
                # selected public group even after the alert was heard.
                press(station,wait,91 if slot==1 else 46001,slot=slot,source=user,kind="tg",payload=speech)
                assert not station.uplink and "connected" not in mobile.events
                station.board.clear()
                wait(3.1)
                assert received(station.board,[],RING_GROUP,True,REPLY,slot)[0]
            if trial and slot == 2:
                press(station,wait,REPLY,slot=slot,source=user)
            else:
                press(station,wait,RING_GROUP,slot=slot,source=user,kind="tg")
            until(lambda:"connected" in mobile.events)
            wait(.9)
            assert received(station.board,[],user,False,REPLY,slot)[0]
            assert not received(station.board,[],user,False,REPLY,3-slot)[0]
            mobile.samples.clear()
            press(station,wait,REPLY,slot=slot,source=user,payload=speech)
            wait(.4)
            assert sum(max(map(abs,unpack("<160h",x)))>500 for x in mobile.samples)>=20
            if presets:
                check_return_audio(slot,user,REPLY)
            press(station,wait,HANGUP,slot=slot,source=user)
            until(lambda:"ended" in mobile.events)
            assert not station.uplink and not reg.released
            wait(1.6)
        wait(8.1)
        mobile.events.clear()
        if presets:
            press(station,wait,PRESETS[1],source=FIRST,slot=1)
            wait(.8)
            assert not reg.challenge.challenged and not station.uplink
            (runtime/"lock-request").touch()
            until(lambda:(runtime/"locked").exists())
            press(station,wait,PHONE,source=FIRST,slot=1)
            wait(.8)
            assert not reg.challenge.challenged and "incoming" not in mobile.events
            (runtime/"attempted").touch()
            until(lambda:(runtime/"released").exists())
            wait(3)
            assert not reg.challenge.challenged and "incoming" not in mobile.events
            for slot,user in ((1,FIRST),(2,SECOND)):
                mobile.events.clear()
                press(station,wait,PHONE,source=user,slot=slot)
                until(lambda:"incoming" in mobile.events)
                assert "recipient:first" in mobile.events
                assert len(reg.challenge.authenticated)==slot
                assert reg.challenge.challenged==reg.challenge.authenticated
                mobile.send("A")
                until(lambda:"connected" in mobile.events)
                wait(.95)
                mobile.samples.clear()
                press(station,wait,PHONE,payload=speech,source=user,slot=slot)
                wait(.4)
                assert sum(max(map(abs,unpack("<160h",x)))>500 for x in mobile.samples)>=20
                check_return_audio(slot,user,PHONE)
                if slot==1:
                    mobile.send("H")
                else:
                    press(station,wait,HANGUP,slot=slot,source=user)
                until(lambda:"ended" in mobile.events)
                assert not station.uplink and not reg.released
                wait(8.1)
            print("Only the configured preset reached the isolated proxy on both slots, no deferred dial")
        else:
            press(station,wait,PHONE,source=FIRST,slot=1)
            wait(.5)
            assert not reg.challenge.challenged and "incoming" not in mobile.events
            assert not station.uplink and not reg.released
            print("Distinct service users: two inbound pickups and audio, no outgoing INVITE, no public traffic")
        if trial:
            print("Both default TG replies suppressed, group and private pickup verified",flush=True)
            (runtime/"checked").touch()
            until(lambda:(runtime/"final").exists(),TRIAL_SECONDS+10)
            mobile.events.clear()
            station.board.clear()
            mobile.send("D")
            until(lambda:"ringing" in mobile.events)
            wait(1.7)
            press(station,wait,REPLY,slot=2,source=SECOND)
            until(lambda:"connected" in mobile.events)
            until(lambda:"ended" in mobile.events,15)
            until(lambda:(runtime/"expired").exists(),8)
            # No late call or public fallback after expiry, even though the
            # operator line is still registered and a known handset keys up.
            mobile.events.clear()
            station.board.clear()
            mobile.send("D")
            until(lambda:"ended" in mobile.events)
            assert not set(mobile.events).intersection(("ringing","connected"))
            press(station,wait,91,slot=1,source=FIRST,kind="tg",payload=speech)
            wait(.5)
            assert not station.uplink and not reg.released
            assert not received(station.board,[],RING_GROUP,True,REPLY,1)[0]
        (runtime/"done").touch()
        until(lambda:reg.released=={"line-auth"},20)


def run(trial=False, presets=False):
    if trial and presets:
        raise ValueError('Trial cannot originate calls')
    if os.geteuid()!=0 or not __debug__:
        raise RuntimeError("Use the staged service verification")
    subprocess.run(["sha256sum","--check","--quiet","SHA256SUMS"],cwd=BASE,check=True)
    common = ["systemd-run","--collect","--quiet","-p","RuntimeMaxSec=215" if trial else "RuntimeMaxSec=155",
              "--working-directory="+str(BASE),
              "--setenv=PYTHONPATH="+str(BASE/"dashboard")+":"+str(BASE/"labs/sip")]
    def manager(*args):
        return subprocess.run(["systemctl",*args],check=True,capture_output=True,text=True,timeout=35).stdout.strip()
    def pid(unit):
        return int(manager("show","--property=MainPID","--value",unit))

    with ExitStack() as stack:
        radio = RADIO+"-isolated"
        line = LINE+"-isolated"
        directory = Path("/run")/PEERS
        snapshots = [r"SetCredential=sip-route-v1:local-v1\n",r"SetCredential=sip-policy:inbound-v1\n",
                     "SetCredential=bridge.json:"+json.dumps(bridge_config(SECOND,[FIRST,SECOND]),separators=(",",":"))]
        if trial:
            snapshots[1] = r"SetCredential=sip-policy:trial-v1\n"

        if presets:
            snapshots[1] = r"SetCredential=sip-policy:presets-v1\n"

        def options(unit, namespace):
            cmd = [*common,"--unit="+unit,"-p","RuntimeDirectory="+unit,
                   "-p","RuntimeDirectoryMode=0700","-p","DynamicUser=yes","-p","PrivateDevices=yes",
                   "-p","PrivateTmp=yes","-p","NoNewPrivileges=yes","-p","ProtectSystem=strict",
                   "-p","ProtectHome=yes","-p","CapabilityBoundingSet=","-p","LimitCORE=0",
                   "-p","TemporaryFileSystem=/etc/mmdvm-dmr:ro,nosuid,noexec,nodev",
                   "-p","InaccessiblePaths=-/etc/credstore.encrypted",
                   "-p","RestrictAddressFamilies=AF_INET AF_UNIX AF_NETLINK",
                   "-p","NetworkNamespacePath="+str(namespace) if namespace else "PrivateNetwork=yes"]
            if unit != PEERS:
                for grant in snapshots:
                    cmd += ["-p",grant]
                cmd += ["-p","KillMode=mixed","-p","TimeoutStopSec=25"]
            return cmd

        def wait(predicate,timeout=25):
            deadline = monotonic()+timeout
            while not predicate():
                if monotonic() >= deadline:
                    raise TimeoutError("Isolated services did not reach the expected state")
                sleep(.1)

        def start(unit, args):
            subprocess.run(args,check=True)
            stack.callback(subprocess.run,["systemctl","stop",unit],capture_output=True,timeout=35)

        start(radio,options(radio,None)+["-p","IPAddressDeny=any","-p","IPAddressAllow=127.0.0.1/32",
              "-p","SocketBindDeny=any","-p","SocketBindAllow=ipv4:udp:62032","-p","TasksMax=8",
              "/usr/bin/python3","-B","labs/sip/linked_guard.py","--service"])
        wait(lambda:(Path("/run")/radio/"state").is_file())
        namespace = Path(f"/proc/{pid(radio)}/ns/net")
        assert not namespace.samefile("/proc/self/ns/net")
        process = subprocess.Popen(options(PEERS,namespace)+["--wait","--pipe",
                    "/usr/bin/python3","-B","-u","labs/sip/check_linked_units.py","--trial-peers" if trial else "--preset-peers" if presets else "--peers"])
        stack.callback(process.wait,timeout=10)
        stack.callback(subprocess.run,["systemctl","stop",PEERS],capture_output=True,timeout=20)
        wait(lambda:(directory/"proxy").exists())
        lock_path = Path("/run/lock/dmr-sip-isolated-test.lock")
        lock = stack.enter_context(lock_path.open("xb"))
        stack.callback(lock_path.unlink)
        lock_path.chmod(0o600)
        extra = ["-p","OpenFile="+str(lock_path)+":trial-maintenance:read-only"]
        if presets:
            extra += ["-p","SetCredential="+PRESET_FILE+":"+json.dumps({str(PHONE):"0491570006"})]
        start(line,options(line,namespace)+extra+[
            "-p",r"SetCredential=sip-line:profile-v1\nisolated-test-fixture\n127.0.0.1\n15066\nudp\nradio\nline-auth\nvoice.invalid\n",
            "/usr/bin/python3","-B","labs/sip/linked_line.py","--service"])
        state = Path("/run")/line/"state"
        wait(lambda:process.poll() is not None or state.exists() and state.read_text().strip()=="standby")
        assert process.poll() is None
        uids = {(Path("/run")/user).stat().st_uid for user in (line,radio,PEERS)}
        assert len(uids)==3 and 0 not in uids
        original = pid(line)
        assert original>1 and namespace.samefile(f"/proc/{original}/ns/net")
        if trial:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            manager("kill","--kill-whom=main","--signal=RTMIN",line)
            sleep(1.4)
            assert state.read_text().strip()=="standby" and pid(line)==original
            fcntl.flock(lock,fcntl.LOCK_UN)
            sleep(1.4)
            assert state.read_text().strip()=="standby" and pid(line)==original
            # Verify explicit cancellation, including a prompt-free standby.
            manager("kill","--kill-whom=main","--signal=RTMIN",line)
            wait(lambda:state.read_text().strip()=="armed",35)
            manager("kill","--kill-whom=main","--signal=USR2",line)
            wait(lambda:state.read_text().strip()=="standby",5)
            sleep(1)
            assert state.read_text().strip()=="standby" and pid(line)==original
        start_time = monotonic()
        manager("kill","--kill-whom=main","--signal=RTMIN",line)
        wait(lambda:state.read_text().strip()=="armed",35)
        from dmr_dashboard.sip_panel import bridge_status
        tmp = Path(stack.enter_context(TemporaryDirectory()))
        policy = tmp/"sip-policy"
        mode = "trial-v1" if trial else "presets-v1" if presets else "inbound-v1"
        policy.write_text(mode+"\n")
        def panel():
            return bridge_status(state.parent,Path("/run")/radio,policy,state.read_text().strip(),"paired")
        wait(lambda:panel()["active"] is True,5)
        assert panel()["mode"] == mode and panel()["outbound"] is presets
        if not trial:
            # Registration and standby must not block settings writes.
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            fcntl.flock(lock,fcntl.LOCK_UN)
        (directory/"armed").touch(exist_ok=False)
        if not trial:
            for index in range(4 if presets else 2):
                if index==2:
                    wait(lambda:(directory/"lock-request").exists(),25)
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    (directory/"locked").touch()
                    wait(lambda:(directory/"attempted").exists(),8)
                    fcntl.flock(lock,fcntl.LOCK_UN)
                    wait(lambda:state.read_text().strip()=="armed",8)
                    (directory/"released").touch()
                wait(lambda:state.read_text().strip()=="in-call",25)
                try:
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    raise AssertionError("Unprotected call")
                wait(lambda:state.read_text().strip()=="armed",20)
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                fcntl.flock(lock,fcntl.LOCK_UN)
            print("All calls excluded maintenance and returned the lock in standby")
        if trial:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise AssertionError("Trial allowed concurrent maintenance")
            wait(lambda:process.poll() is not None or (directory/"checked").exists(),70)
            assert process.poll() is None
            report = Path("/run")/radio/"trial.json"
            snapshot = report.read_text()
            assert str(FIRST) not in snapshot and str(SECOND) not in snapshot
            events = json.loads(snapshot)["events"]
            for slot,answer in ((1,"alert-group"),(2,"reply")):
                attempts = [e for e in events if e["slot"]==slot and e["event"]=="ptt"]
                assert any(e["mode"]=="other-group" and e["offered"] for e in attempts), events
                assert any(e["mode"]==answer and e["offered"] for e in attempts), events
                assert any(e["mode"]=="reply" and e["state"]=="connected" for e in attempts), events
                assert any(e["event"]=="connected" and e["slot"]==slot for e in events)
            summary = panel()
            assert summary["active"] and summary["events"] and 0 < summary["remaining"] < TRIAL_SECONDS
            assert all(set(row)=={"slot","event","delay"} for row in summary["events"])
            # A duplicate request must not extend the original deadline.
            manager("kill","--kill-whom=main","--signal=RTMIN",line)
            wait(lambda:process.poll() is not None or monotonic() >= start_time+TRIAL_SECONDS-9,TRIAL_SECONDS)
            (directory/"final").touch(exist_ok=False)
            wait(lambda:process.poll() is not None or state.read_text().strip()=="in-call",6)
            wait(lambda:process.poll() is not None or state.read_text().strip()=="standby",12)
            wait(lambda:panel()["active"] is False,2)
            assert panel()["remaining"] is None
            elapsed = monotonic()-start_time
            assert process.poll() is None and TRIAL_SECONDS <= elapsed < TRIAL_SECONDS+3, elapsed
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            fcntl.flock(lock,fcntl.LOCK_UN)
            (directory/"expired").touch(exist_ok=False)
            print("Trial panel verified, active call released at %.1fs, no extension"%elapsed)
        wait(lambda:process.poll() is not None or (directory/"done").exists(),75)
        assert process.poll() is None and pid(line)==original
        assert int((state.parent/"renewals").read_text())>0
        assert (Path("/run")/radio/"state").read_text().strip()=="peers"
        manager("stop",line)
        assert process.wait(timeout=25)==0
        print("Single registration and renewals confirmed, explicit disarm and release completed")


if __name__ == "__main__":
    if sys.argv[1:] in (["--peers"],["--trial-peers"],["--preset-peers"]):
        peer(sys.argv[1]=="--trial-peers",sys.argv[1]=="--preset-peers")
    elif sys.argv[1:] == ["--presets"]:
        run(presets=True)
    elif sys.argv[1:] == ["--trial"]:
        run(trial=True)
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit(2)
