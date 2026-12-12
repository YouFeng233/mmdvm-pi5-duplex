# SPDX-License-Identifier: GPL-2.0-or-later
"""Three separate systemd users. Only the virtual modem namespace is shared."""
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from dmr_dashboard.sip_plan import PHONE, RING_GROUP, REPLY, HANGUP
from dmr_dashboard.sip_route import bridge_config
from peers import isolated
from voice_link import LINE, RADIO

BASE = Path(__file__).resolve().parents[2]
PEERS = "dmr-voice-peers"
FIRST, SECOND = 1000021, 1000999


def peer():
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

        (runtime/"proxy").touch()
        until(lambda:station.registered and reg.registered=={"line-auth","mobile"},30)
        until(lambda:(runtime/"armed").exists(),35)
        speech = encode(test_tone(i,440) for i in range(54))
        for slot,user in ((1,FIRST),(2,SECOND)):
            mobile.events.clear()
            station.board.clear()
            mobile.send("D")
            until(lambda:"ringing" in mobile.events)
            wait(1.7)
            for side in (1,2):
                assert received(station.board,[],RING_GROUP,True,REPLY,side)[0]
            press(station,wait,RING_GROUP,slot=slot,source=user,kind="tg")
            until(lambda:"connected" in mobile.events)
            wait(.9)
            assert received(station.board,[],user,False,REPLY,slot)[0]
            assert not received(station.board,[],user,False,REPLY,3-slot)[0]
            mobile.samples.clear()
            press(station,wait,REPLY,slot=slot,source=user,payload=speech)
            wait(.4)
            assert sum(max(map(abs,unpack("<160h",x)))>500 for x in mobile.samples)>=20
            press(station,wait,HANGUP,slot=slot,source=user)
            until(lambda:"ended" in mobile.events)
            assert not station.uplink and not reg.released
            wait(1.6)
        wait(8.1)
        mobile.events.clear()
        press(station,wait,PHONE,source=FIRST,slot=1)
        wait(.5)
        assert not reg.challenge.challenged and "incoming" not in mobile.events
        assert not station.uplink and not reg.released
        print("Distinct service users: two inbound pickups and audio, no outgoing INVITE, no public traffic")
        (runtime/"done").touch()
        until(lambda:reg.released=={"line-auth"},20)


def run():
    if os.geteuid()!=0 or not __debug__:
        raise RuntimeError("Use the staged service verification")
    subprocess.run(["sha256sum","--check","--quiet","SHA256SUMS"],cwd=BASE,check=True)
    common = ["systemd-run","--collect","--quiet","-p","RuntimeMaxSec=155",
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
                    "/usr/bin/python3","-B","-u","labs/sip/check_linked_units.py","--peers"])
        stack.callback(process.wait,timeout=10)
        stack.callback(subprocess.run,["systemctl","stop",PEERS],capture_output=True,timeout=20)
        wait(lambda:(directory/"proxy").exists())
        start(line,options(line,namespace)+[
            "-p",r"SetCredential=sip-line:profile-v1\nisolated-test-fixture\n127.0.0.1\n15066\nudp\nradio\nline-auth\nvoice.invalid\n",
            "/usr/bin/python3","-B","labs/sip/linked_line.py","--service"])
        state = Path("/run")/line/"state"
        wait(lambda:process.poll() is not None or state.exists() and state.read_text().strip()=="standby")
        assert process.poll() is None
        uids = {(Path("/run")/user).stat().st_uid for user in (line,radio,PEERS)}
        assert len(uids)==3 and 0 not in uids
        original = pid(line)
        assert original>1 and namespace.samefile(f"/proc/{original}/ns/net")
        manager("kill","--kill-whom=main","--signal=RTMIN",line)
        wait(lambda:state.read_text().strip()=="armed",35)
        (directory/"armed").touch(exist_ok=False)
        wait(lambda:process.poll() is not None or (directory/"done").exists(),75)
        assert process.poll() is None and pid(line)==original
        assert int((state.parent/"renewals").read_text())>0
        assert (Path("/run")/radio/"state").read_text().strip()=="peers"
        manager("stop",line)
        assert process.wait(timeout=25)==0
        print("Single registration and renewals confirmed, explicit disarm and release completed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--peers"]:
        peer()
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit(2)
