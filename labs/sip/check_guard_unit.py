# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the actual systemd guard sandbox and two local peers without host networking."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from dmr_dashboard.sip_route import BRIDGE, GATEWAY, HOST
from peers import LOCAL, isolated

UNIT = "dmr-guard-private-test.service"
BASE = Path(__file__).resolve().parents[2]
STATE = Path("/run/dmr-guard-private-test/state")


def probe():
    isolated()
    from check_guard import stream
    from dmr_dashboard.sip_plan import PHONE
    from radio import OWNER
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as host, \
            socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as gateway:
        host.bind((LOCAL,HOST))
        gateway.bind((LOCAL,GATEWAY))
        host.settimeout(1)
        gateway.settimeout(1)
        via = (LOCAL,BRIDGE)
        for source,other in ((host,gateway),(gateway,host)):
            source.sendto(b"DMRP",via)
            assert other.recvfrom(64)==(b"DMRP",via)
            for raw in stream(1,OWNER,PHONE,"pc"):
                source.sendto(raw,via)
            for raw in stream(2,OWNER,91,"tg",b"NEXT"):
                source.sendto(raw,via)
                assert other.recvfrom(64)==(raw,via)


def run():
    if os.geteuid()!=0 or not __debug__:
        raise RuntimeError("Run the staged check as an administrator")
    subprocess.run(["sha256sum","--check","--quiet","SHA256SUMS"],cwd=BASE,check=True)
    unit = Path(__file__).with_name("dmr-route-guard.service")
    section = unit.read_text().split("[Service]\n")[1].split("[Install]")[0]
    # Keep production hardening, bind restrictions and IP rules. Give the
    # service a separate runtime directory, synthetic marker and network.
    overrides = {"WorkingDirectory", "Environment", "ExecStartPre", "ExecStart",
                 "RuntimeDirectory", "LoadCredential", "Restart", "RestartSec"}
    common = ["systemd-run","--collect","--quiet","-p","RuntimeMaxSec=45",
              "--working-directory="+str(BASE),
              "--setenv=PYTHONPATH="+str(BASE/"dashboard")+":"+str(BASE/"labs/sip")]
    cmd = [*common,"--unit="+UNIT,"-p","PrivateNetwork=yes","-p","RuntimeDirectory="+STATE.parent.name,
           "-p",r"SetCredential=sip-route-v1:local-v1\n"]
    for line in section.splitlines():
        if line and line.partition("=")[0] not in overrides:
            cmd.extend(["-p",line])
    cmd += ["/usr/bin/python3","-B","-u","labs/sip/route_guard.py"]
    subprocess.run(cmd,check=True)
    try:
        until = time.monotonic()+10
        while not STATE.exists():
            if time.monotonic()>=until:
                raise TimeoutError("Guard did not start")
            time.sleep(.1)
        pid = int(subprocess.check_output(["systemctl","show","--property=MainPID","--value",UNIT]))
        assert pid>1 and STATE.read_bytes()==b"listening\n"
        namespace = Path(f"/proc/{pid}/ns/net")
        assert not namespace.samefile("/proc/self/ns/net")
        # A second DynamicUser joins only the private network. Its own
        # isolation checks run before creating any virtual radio endpoints.
        subprocess.run([*common,"--wait","--pipe","-p","NetworkNamespacePath="+str(namespace),
                        "-p","DynamicUser=yes","-p","PrivateDevices=yes","-p","ProtectSystem=strict",
                        "-p","ProtectHome=yes","-p","NoNewPrivileges=yes","-p","CapabilityBoundingSet=",
                        "-p","InaccessiblePaths=-/etc/mmdvm-dmr -/etc/credstore.encrypted",
                        "/usr/bin/python3","-B","labs/sip/check_guard_unit.py","--peer"],check=True)
        assert STATE.read_bytes()==b"peers\n"
        print("systemd private guard: both heartbeats, private filtering, byte-exact public frames")
    finally:
        subprocess.run(["systemctl","stop",UNIT],check=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--peer"]:
        probe()
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit(2)
