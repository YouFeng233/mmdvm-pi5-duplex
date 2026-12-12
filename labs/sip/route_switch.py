# SPDX-License-Identifier: GPL-2.0-or-later
"""Local administrator's guarded Host port transition. Never starts a SIP or phone bridge."""
import argparse
import grp
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from time import monotonic, sleep

from dmr_dashboard.maintenance import configuration_write
from dmr_dashboard.settings import render, validate
from dmr_dashboard.sip_route import HOST, BRIDGE, GATEWAY, MARKER

ROOT = Path("/etc/mmdvm-dmr")
HOST_UNIT = "mmdvm-dmr-host.service"
GATEWAY_UNIT = "mmdvm-dmr-gateway.service"
GUARD = "dmr-route-guard.service"
FLAG = "sip-route-v1"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path, mode, group=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 65536
                and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == mode
                and (group is None or info.st_gid == group), "Unexpected configuration file or permissions")
        return stream.read(65537)


def replace(path, content, group=None):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".guard-")
    try:
        with os.fdopen(fd, "wb") as stream:
            if group is not None:
                os.fchown(fd, -1, group)
                os.fchmod(fd, 0o640)
            stream.write(content)
            stream.flush()
            os.fsync(fd)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    sync(path.parent)


def sync(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Plan:
    """Only accept the two exact layouts emitted by this dashboard."""
    def __init__(self, root, gid):
        self.root, self.gid = root, gid
        meta = root.lstat()
        require(stat.S_ISDIR(meta.st_mode) and meta.st_uid == os.geteuid()
                and not meta.st_mode & 0o022, "Unsafe configuration directory")
        require(read(root/"configured", 0o600) == b"configured\n", "Station not configured")
        for name in (".RFPrivacy.pending", "Privacy.json"):
            require(not os.path.lexists(root/name), "Incompatible radio or phone policy")
        settings = validate(json.loads(read(root/"settings.json", 0o600)))
        require(settings["slot1"] and settings["slot2"], "Both slots required")
        direct = render(settings)
        paired = render(settings, sip_route=True)
        self.old, self.new = direct["Host.ini"].encode(), paired["Host.ini"].encode()
        self.host = root/"Host.ini"
        self.marker = root/FLAG
        require(direct["Gateway.ini"] == paired["Gateway.ini"] and
                read(root/"Gateway.ini", 0o640, gid) == direct["Gateway.ini"].encode(),
                "Gateway differs from current dashboard settings")
        actual = read(self.host, 0o640, gid)
        require(actual in (self.old, self.new), "Host differs from current dashboard settings")
        marked = os.path.lexists(self.marker)
        if marked:
            require(read(self.marker, 0o600) == MARKER, "Invalid routing marker")
        self.layout = ("paired" if marked else "interrupted") if actual == self.new else (
            "interrupted" if marked else "direct")


def owns(pid, port):
    """Check the actual UDP socket registered to the expected service process."""
    if pid < 2:
        return False
    try:
        rows = [line.split() for line in Path("/proc/net/udp").read_text().splitlines()[1:]]
        hits = [r for r in rows if r[1].endswith(f":{port:04X}")]
        if len(hits) != 1 or hits[0][1][:8] != "0100007F":
            return False
        inode = "socket:[" + hits[0][9] + "]"
        return any(os.readlink(f) == inode for f in Path(f"/proc/{pid}/fd").iterdir())
    except (OSError, IndexError):
        return False


class Services:
    state = Path("/run/dmr-route-guard/state")

    @staticmethod
    def call(*args):
        return subprocess.run(["/usr/bin/systemctl", *args], capture_output=True,
                              text=True, timeout=32, check=True).stdout.strip()

    def pid(self, name):
        return int(self.call("show", "--value", "--property=MainPID", name))

    def verify_unit(self):
        here = Path(__file__).resolve().parent
        base = Path("/opt/dmr-sip-lab/guard")
        unit = Path("/etc/systemd/system")/GUARD
        require(base.resolve(strict=True) == here.parents[1] and
                read(unit, 0o644) == (here/GUARD).read_bytes(), "Guard package is not installed")
        props = dict(s.split("=",1) for s in self.call("show", GUARD,
            "--property=FragmentPath,DropInPaths,NeedDaemonReload,UnitFileState").splitlines())
        require(props.get("FragmentPath") == str(unit) and props.get("DropInPaths") == ""
                and props.get("NeedDaemonReload") == "no" and props.get("UnitFileState") == "enabled",
                "Expected exactly the enabled guard unit")

    def wait(self):
        sleep(.25)


def ready(services, gateway):
    host = services.pid(HOST_UNIT)
    if not owns(host, HOST):
        return False
    guard = services.pid(GUARD)
    if not (owns(guard, BRIDGE)
            and services.pid(GATEWAY_UNIT) == gateway and owns(gateway, GATEWAY)):
        return False
    try:
        info = services.state.lstat()
        return (stat.S_ISREG(info.st_mode) and info.st_size == 6
                and info.st_uid == Path(f"/proc/{guard}").stat().st_uid
                and services.state.read_bytes() == b"peers\n")
    except OSError:
        return False


def pair(root, gid, services):
    """Caller holds the dashboard maintenance lock. No fallback after commit."""
    plan = Plan(root, gid)
    require(not os.path.lexists(root/"sip-policy"), "Disable the telephone policy before re-pairing")
    services.verify_unit()
    gateway = services.pid(GATEWAY_UNIT)
    require(owns(gateway, GATEWAY), "Gateway is not listening on its configured port")
    fresh = plan.layout == "direct"
    if fresh:
        require(owns(services.pid(HOST_UNIT), BRIDGE) and not services.pid(GUARD),
                "Station is not running in the original layout")
    elif plan.layout == "paired" and ready(services, gateway):
        return "already-paired"
    try:
        services.call("stop", HOST_UNIT)
        require(not services.pid(HOST_UNIT), "Host did not stop")
        if not fresh:
            services.call("stop", GUARD)
        # The Host loses its direct route before the guard is started. On a
        # power loss in this window another --pair completes the transition.
        replace(plan.host, plan.new, gid)
        replace(plan.marker, MARKER)
        require(Plan(root, gid).layout == "paired", "Failed to persist protected ports")
        services.call("start", GUARD)
        services.call("start", HOST_UNIT)
        deadline = monotonic() + 30
        while not ready(services, gateway):
            if monotonic() >= deadline:
                raise TimeoutError("No two-sided heartbeat")
            services.wait()
        require(Plan(root, gid).layout == "paired", "Station changed during pairing")
        return "paired"
    except Exception:
        # Only an uncommitted first trial can return to the known direct mode.
        # Never restore a direct route after a crash or a later guard failure.
        if fresh:
            services.call("stop", HOST_UNIT)
            services.call("stop", GUARD)
            require(not services.pid(HOST_UNIT) and not services.pid(GUARD), "Rollback could not stop peers")
            current = Plan(root, gid)
            require(current.old == plan.old and current.new == plan.new, "Rollback inputs changed")
            plan.marker.unlink(missing_ok=True)
            sync(root)
            replace(plan.host, plan.old, gid)
            services.call("start", HOST_UNIT)
            deadline = monotonic()+15
            while not owns(services.pid(HOST_UNIT), BRIDGE):
                if monotonic() >= deadline:
                    raise TimeoutError("Direct Host did not recover")
                services.wait()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", action="store_true", help="Restart Host and enable the local filter only")
    args = parser.parse_args()
    require(os.geteuid() == 0, "Expected a local administrator")
    gid = grp.getgrnam("mmdvm").gr_gid
    services = Services()
    if args.pair:
        with configuration_write(Path("/")):
            print(pair(ROOT, gid, services))
    else:
        plan = Plan(ROOT, gid)
        gateway = services.pid(GATEWAY_UNIT)
        print(json.dumps(dict(layout=plan.layout, gateway=owns(gateway, GATEWAY),
            direct_host=owns(services.pid(HOST_UNIT), BRIDGE), paired_peers=ready(services, gateway))))


if __name__ == "__main__":
    main()
