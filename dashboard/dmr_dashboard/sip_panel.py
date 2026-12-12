"""Private dashboard view of the optional SIP subscriber. Never sends SIP commands."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from .sip_plan import PRESETS, describe, PRESET_FILE

ALIASES = tuple(map(str,PRESETS))
STATES = {"starting", "standby", "offline", "arming", "armed", "in-call"}


def read_file(path, limit):
    # The line runtime directory is owned by a separate dynamic user.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit or info.st_nlink != 1:
            raise ValueError("Invalid SIP file")
        return stream.read(limit+1).decode("ascii").strip()


def line_status(root=Path("/")):
    result = {"state": "unknown", "autostart": None, "uptime": None, "renewals": None}
    try:
        query = subprocess.run([
            "/usr/bin/systemctl", "show", "dmr-sip-line.service",
            "--property=LoadState,ActiveState,UnitFileState,ActiveEnterTimestampMonotonic,MainPID"
        ], capture_output=True, text=True, timeout=2)
        unit = dict(line.split("=", 1) for line in query.stdout.splitlines() if "=" in line)
        if unit.get("LoadState") == "not-found":
            return {**result, "state": "absent"}
        if query.returncode or unit.get("LoadState") != "loaded":
            return result
        result["autostart"] = unit.get("UnitFileState") == "enabled"
        if unit.get("ActiveState") in ("inactive", "failed"):
            return {**result, "state": "stopped"}
        if unit.get("ActiveState") != "active" or int(unit.get("MainPID", "0")) <= 1:
            return result
        runtime = root / "run/dmr-sip-line"
        if not stat.S_ISDIR(runtime.lstat().st_mode):
            return result
        state = read_file(runtime / "state", 32)
        if state not in STATES:
            return result
        try:
            count = read_file(runtime / "renewals", 16)
        except FileNotFoundError:
            count = "0"
        if re.fullmatch(r"[0-9]{1,12}", count):
            result["renewals"] = int(count)
        since = int(unit.get("ActiveEnterTimestampMonotonic", "0"))
        if 0 < since <= time.monotonic_ns() // 1000:
            result["uptime"] = int(time.monotonic() - since / 1_000_000)
        result["state"] = state
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return result


def mobile(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|\+61)4[0-9]{8}", value):
        raise ValueError("请输入澳洲手机号，格式为 04xxxxxxxx 或 +614xxxxxxxx。")
    return "0" + value[-9:]


def presets(directory, change=None):
    # Drafts are separate from both the radio settings and the SIP credentials.
    path = directory / PRESET_FILE
    try:
        book = json.loads(read_file(path, 512))
        if type(book) is not dict or set(book) - set(ALIASES):
            raise ValueError()
        book = {key: mobile(number) for key, number in book.items()}
    except FileNotFoundError:
        book = {}
    except ValueError:
        raise ValueError("无法读取本机电话预设。") from None
    if change is not None:
        if (type(change) is not dict or set(change) != {"id", "number"} or
                change["id"] not in ALIASES):
            raise ValueError("电话预设无效。")
        key = change["id"]
        if change["number"] is None:
            book.pop(key, None)
        else:
            book[key] = mobile(change["number"])
        if len(set(book.values())) != len(book):
            raise ValueError("两个预设不能使用同一个号码。")
        from .control import write_atomic
        write_atomic(path, (json.dumps(book, sort_keys=True)+"\n").encode("ascii"))
    return {key: book[key][-4:] if key in book else None for key in ALIASES}



def handsets(controller, change=None):
    """A private draft for the bridge. Saving never activates a route or call."""
    import hashlib
    from .sip_route import bridge_config, route_status
    settings = controller.load()
    station = settings.get("dmr_id")
    path = controller.root/"sip-handsets-v1.json"
    members = []
    error = None
    raw = ""
    try:
        raw = read_file(path,1024)
        data = json.loads(raw)
        if type(data) is not dict or not data or data!=bridge_config(data.get("station"),data.get("members")):
            raise ValueError()
        members = data["members"]
        if data["station"] != station:
            error = "station"
    except FileNotFoundError:
        pass
    except (ValueError,OSError):
        error = "invalid"
    revision = hashlib.sha256((str(station)+"\n"+raw).encode()).hexdigest()
    if change is not None:
        if (type(change) is not dict or set(change)!={"members","revision"}
                or change["revision"]!=revision or error=="invalid"):
            raise ValueError("手台名单已变化或无法读取，请刷新后检查。")
        config = bridge_config(station,change["members"])
        from .control import write_atomic
        write_atomic(path,json.dumps(config,sort_keys=True).encode("ascii"))
        return handsets(controller)
    blocked = []
    if settings.get("rf_whitelist_enabled"):
        blocked = [n for n in members if n not in settings.get("rf_whitelist_ids",[])]
    return dict(members=members, revision=revision, error=error, blocked=blocked,
                configured=bool(station), shared=station in members,
                route=route_status(controller.root,settings))

def status(controller):
    from .sip_account import view
    settings = controller.load()
    line = line_status(controller.maintenance_root) if not controller.dry_run else {
        "state": "absent", "autostart": None, "uptime": None, "renewals": None}
    return {"ok": True, "line": line, "account": view(controller.root), "presets": presets(controller.root),
            "number_plan": describe(), "handsets": handsets(controller),
            "enabled": [bool(settings.get("slot1")), bool(settings.get("slot2"))],
            "radio_bridge": False, "outbound": False}
