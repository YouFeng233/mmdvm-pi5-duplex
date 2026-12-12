"""Private dashboard view of the optional SIP subscriber. Never sends SIP commands."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from .sip_plan import PRESETS, describe, PRESET_FILE, fingerprint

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

def recent_trial_events(path):
    """Whitelist display values. Never return the service file to the browser."""
    log = json.loads(read_file(path, 12288))
    if type(log) is not dict or log.get("version") != 1:
        raise ValueError("Invalid trial report")
    events = log.get("events")
    if type(events) is not list or len(events) > 32:
        raise ValueError("Invalid trial events")
    rows = []
    for item in events:
        if type(item) is not dict:
            raise ValueError("Invalid trial event")
        slot = item.get("slot")
        if type(slot) is not int or slot not in (1, 2):
            continue
        name = item.get("event")
        if name == "ptt":
            name = item.get("mode")
            if name not in ("alert-group", "reply", "control", "preset", "other-private", "other-group"):
                continue
            if item.get("state") == "ringing":
                if name == "other-group" and item.get("offered") is True:
                    name = "wrong-group"
                elif name in ("alert-group", "reply") and item.get("offered") is False:
                    name = "outside-window"
        elif name not in ("prompt-sent", "connected", "reply-collision", "reply-timeout",
                          "reply-too-long", "reply-invalid"):
            continue
        delay = item.get("after_ms") if item.get("offered") is True else None
        rows.append(dict(slot=slot, event=name,
                         delay=delay if type(delay) is int and 0 <= delay <= 3000 else None))
    return rows[-8:][::-1]


def bridge_status(line_dir, guard_dir, policy, state, route):
    """Require fresh matching reports from both sides, independent of stored drafts."""
    unknown = dict(mode="unknown", active=None, outbound=None, events=[], remaining=None)
    try:
        paths = [line_dir/"voice.json", guard_dir/"voice.json"]
        for d in (line_dir,guard_dir):
            try:
                if not stat.S_ISDIR(d.lstat().st_mode):
                    return unknown
            except FileNotFoundError:
                pass
        try:
            mode = read_file(policy,32)
        except FileNotFoundError:
            if any(os.path.lexists(p) for p in paths):
                return unknown
            return dict(mode="off",active=False,outbound=False,events=[],remaining=None)
        if mode not in ("inbound-v1","presets-v1","trial-v1") or route != "paired":
            return unknown
        if state not in ("standby","armed","in-call","arming","offline"):
            return unknown
        line,guard = [json.loads(read_file(path,512)) for path in paths]
        now = time.monotonic_ns()//1_000_000
        for doc in (line,guard):
            if (type(doc) is not dict or doc.get("plan") != fingerprint() or doc.get("mode") != mode or type(doc.get("linked")) is not bool
                    or type(doc.get("ms")) is not int or not 0 <= now-doc["ms"] <= 4000
                    or type(doc.get("until")) is not int or not re.fullmatch("[0-9a-f]{64}",doc.get("tag",""))):
                return unknown
        if (line["tag"] != guard["tag"] or line["linked"] != guard["linked"]
                or line["until"] != guard["until"] or guard.get("peers") is not True
                or line.get("state") != state):
            return unknown
        active = state in ("armed","in-call")
        if active and not line["linked"]:
            return unknown
        remaining = None
        events = []
        if mode == "trial-v1":
            if line["linked"]:
                left = line["until"]-now
                if not 0 < left <= 120000:
                    return unknown
                remaining = (left+999)//1000
            events = recent_trial_events(guard_dir/"trial.json")
        return dict(mode=mode,active=active,outbound=active and mode=="presets-v1",
                    events=events,remaining=remaining)
    except (OSError, ValueError, TypeError, RecursionError):
        return unknown


def status(controller):
    from .sip_account import view
    settings = controller.load()
    line = line_status(controller.maintenance_root) if not controller.dry_run else {
        "state": "absent", "autostart": None, "uptime": None, "renewals": None}
    phones = handsets(controller)
    runtime = controller.maintenance_root/"run"
    bridge = bridge_status(runtime/"dmr-sip-line", runtime/"dmr-route-guard",
                           controller.root/"sip-policy", line["state"], phones["route"])
    return {"ok": True, "line": line, "account": view(controller.root), "presets": presets(controller.root),
            "number_plan": describe(), "handsets": phones, "bridge": bridge,
            "enabled": [bool(settings.get("slot1")), bool(settings.get("slot2"))],
            "radio_bridge": bridge["active"], "outbound": bridge["outbound"]}
