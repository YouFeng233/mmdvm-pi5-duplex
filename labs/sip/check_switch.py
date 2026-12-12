# SPDX-License-Identifier: GPL-2.0-or-later
"""Switch a running virtual Host without replacing the native Gateway or its session."""
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace

from check_slot import public_call
from dmr_dashboard.maintenance import configuration_write
from dmr_dashboard.settings import render, validate
from dmr_dashboard.sip_plan import PHONE, RING_GROUP
from dmr_dashboard.sip_route import BRIDGE, GATEWAY, HOST
from peers import CORE, LAB, isolated
from radio import OWNER, STATION, Scenario, SILENCE, press, rf
from route_switch import (FLAG, HOST_UNIT, GATEWAY_UNIT, GUARD, Plan, owns,
                          pair, ready, replace)


def direct(name, ini):
    if name == "Host":
        return re.sub(r"(?m)^GatewayPort=\d+$", f"GatewayPort={GATEWAY}",
                      re.sub(r"(?m)^LocalPort=\d+$", f"LocalPort={BRIDGE}", ini))
    return re.sub(r"(?m)^RptPort=\d+$", f"RptPort={BRIDGE}",
                  re.sub(r"(?m)^LocalPort=\d+$", f"LocalPort={GATEWAY}", ini))


class Units:
    """Substitute process supervision only. Never access the system manager."""
    def __init__(self, root, station):
        self.root = root
        self.station = station
        self.guard = None
        self.host, self.gateway = station.processes
        self.state = root/"run"/"state"
        self.state.parent.mkdir(mode=0o700)
        self.fail = True
        self.actions = []

    def verify_unit(self):
        isolated()

    def pid(self, name):
        p = {HOST_UNIT:self.host, GATEWAY_UNIT:self.gateway, GUARD:self.guard}[name]
        return p.pid if p and p.poll() is None else 0

    def wait(self):
        self.station.pump(.08)

    def call(self, op, name):
        self.actions.append((op,name))
        assert op in ("start","stop") and name in (HOST_UNIT,GUARD)
        s = self.station
        if op == "stop":
            if self.pid(name):
                p = self.host if name == HOST_UNIT else self.guard
                p.terminate()
                p.wait(timeout=8)
            return
        assert not self.pid(name)
        if name == GUARD:
            if self.fail:
                raise RuntimeError("synthetic unit start failure")
            self.guard = subprocess.Popen(
                [sys.executable, "-B", str(Path(__file__).with_name("route_guard.py"))],
                env={**os.environ,"CREDENTIALS_DIRECTORY":str(self.root),
                     "RUNTIME_DIRECTORY":str(self.state.parent)})
            return
        # Keep the paired radio settings intact. Only the virtual device and
        # the synthetic ID database replace host resources in the runtime copy.
        ini = (self.root/"Host.ini").read_text()
        ini = ini.replace("/dev/ttyAMA99",os.ttyname(s.slave))
        ini = ini.replace("/var/lib/dmr-ids/current/users.csv",str(s.root/"users.csv"))
        path = s.root/"Host.ini"
        path.write_text(ini)
        s.pending = b""
        s.tx = s.configured = False
        s.mode = 0
        self.host = subprocess.Popen(
            [str(CORE/"MMDVM-Host"), str(path)], stdout=s.logs[0], stderr=subprocess.STDOUT,
            env={**os.environ,"LD_PRELOAD":str(LAB/"pty.so")})
        s.processes[0] = self.host


def run():
    isolated()
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(TemporaryDirectory()))
        s = stack.enter_context(closing(Scenario(tmp/"station", CORE, None, LAB/"pty.so",
                                               False, config_transform=direct)))
        root = tmp/"config"
        root.mkdir(mode=0o700)
        data = validate(dict(callsign="TEST1", dmr_id=STATION, network_enabled=True,
                             master="127.0.0.1",master_port=s.sock.getsockname()[1],
                             hotspot_password=rf["PASSWORD"].decode(),uart_port="/dev/ttyAMA99",
                             rf_whitelist_enabled=False,rf_whitelist_ids=[OWNER]))
        gid = os.getegid()
        replace(root/"settings.json", json.dumps(data).encode())
        replace(root/"configured", b"configured\n")
        for name,text in render(data).items():
            replace(root/name, text.encode(), gid)
        before = {f.name:f.read_bytes() for f in root.iterdir()}
        units = Units(root,s)
        stack.callback(units.call, "stop", GUARD)

        def configured():
            deadline = monotonic()+30
            while not (s.configured and s.registered):
                assert monotonic()<deadline
                units.wait()
            s.pump(.6)

        def switch():
            with configuration_write(tmp):
                return pair(root,gid,units)

        configured()
        original = units.pid(GATEWAY_UNIT)
        peer = s.peer
        assert owns(units.pid(HOST_UNIT),BRIDGE) and owns(original,GATEWAY)
        try:
            switch()
        except RuntimeError as error:
            assert str(error) == "synthetic unit start failure"
        else:
            raise AssertionError("expected trial rollback")
        assert Plan(root,gid).layout == "direct" and not (root/FLAG).exists()
        assert all((root/k).read_bytes() == v for k,v in before.items())
        configured()
        press(s,s.pump,91,kind="tg",slot=1,payload=SILENCE*18)
        assert len(s.uplink)>=5 and all(int.from_bytes(p[8:11],"big")==91 for p in s.uplink)
        s.uplink.clear()
        print("Initial guard failure restored the exact Host file and normal traffic")
        units.fail = False
        assert switch() == "paired"
        configured()
        assert owns(units.pid(HOST_UNIT),HOST) and ready(units,original)
        count = len(units.actions)
        assert switch() == "already-paired" and len(units.actions) == count
        for slot in (1,2):
            press(s,s.pump,PHONE,slot=slot)
            press(s,s.pump,RING_GROUP,slot=slot,kind="tg")
        assert not s.uplink
        for slot,target in ((1,91),(2,46001)):
            press(s,s.pump,target,slot=slot,kind="tg",payload=SILENCE*18)
            assert len(s.uplink)>=5 and all(int.from_bytes(p[8:11],"big")==target for p in s.uplink)
            s.uplink.clear()
        s.pump(4)
        for slot in (1,2):
            s.board.clear()
            public_call(SimpleNamespace(station=s,wait=s.pump),False,slot=slot)
        assert s.peer == peer and units.pid(GATEWAY_UNIT) == original
        assert all((root/k).read_bytes()==v for k,v in before.items() if k!="Host.ini")
        print("Same Gateway process and UDP peer; both heartbeat sources confirmed")
        print("Idempotent pairing; no preset or alert frames on master; TS1 and TS2 ordinary audio passed")


if __name__ == "__main__":
    run()
