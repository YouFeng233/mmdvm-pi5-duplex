"""Independent, host-sealed SIP accounts. Saving never starts a registration."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time

from .control import write_atomic
from .sip_panel import line_status, read_file

SWITCH = "dmr-sip-switch.service"
LINE = "dmr-sip-line.service"
SLOTS = tuple(str(i) for i in range(1,9))
PROFILE = "sip-profile.json"
PROVIDERS = ("abb", "telstra", "optus", "crazytel", "voipline", "voipms", "custom")
FIELDS = {"provider", "server", "domain", "port", "transport", "username", "auth", "password"}


def hostname(value):
    value = value.lower()
    if not value or len(value)>253 or not value.isascii():
        raise ValueError("请填写有效的 SIP 域名或 IPv4 地址。")
    if re.fullmatch(r"[0-9.]+", value):
        try:
            ip = ipaddress.IPv4Address(value)
            if not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or value.startswith("0.")):
                return value
        except ValueError:
            pass
    elif all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
             for label in value.split(".")) and not value.endswith(".localhost") and value != "localhost":
        return value
    raise ValueError("请填写有效的 SIP 域名或 IPv4 地址。")


def encode(data):
    if (type(data) is not dict or set(data) != FIELDS or type(data["port"]) is not int or
            any(type(data[k]) is not str for k in FIELDS - {"port"}) or
            not 1 <= data["port"] <= 65535 or data["provider"] not in PROVIDERS or
            data["transport"] not in ("udp", "tcp")):
        raise ValueError("请核对运营商、端口和传输协议。")
    host = hostname(data["server"])
    domain = hostname(data["domain"] or host)
    user, password = data["username"], data["password"]
    auth = data["auth"] or user
    if not re.fullmatch(r"[A-Za-z0-9.+_-]{1,62}", user) or not re.fullmatch(r"[A-Za-z0-9.+_@-]{1,126}", auth):
        raise ValueError("请检查 SIP 用户名和认证用户名。")
    if not re.fullmatch(r"[ -~]{1,254}", password) or not password.strip():
        raise ValueError("请填写 SIP 密码，支持 1 到 254 个可打印 ASCII 字符。")
    label = {k:data[k] for k in ("provider","port","transport")}
    label.update(server=host, domain=domain, suffix=user[-3:] if len(user)>4 else "")
    raw = "\n".join(["profile-v1", password, host, str(data["port"]), data["transport"],
                     user, auth, domain, ""]).encode("ascii")
    return label, raw


def seal(raw):
    try:
        result = subprocess.run(["/usr/bin/systemd-creds", "encrypt", "--with-key=host",
                                 "--name=sip-line", "-", "-"], input=raw, capture_output=True,
                                timeout=8, check=True)
        if 32 < len(result.stdout) < 8192:
            return result.stdout.decode("ascii")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    raise ValueError("本机加密失败，未保存账号。")


def load(directory):
    try:
        record = json.loads(read_file(directory / PROFILE, 100000))
        if (not isinstance(record, dict) or type(record.get("accounts")) is not dict or
                set(record["accounts"]) - set(SLOTS)):
            raise ValueError()
        return record
    except FileNotFoundError:
        return {"state":"idle", "accounts":{}}
    except ValueError:
        raise ValueError("无法读取本机线路配置。") from None


def store(directory, record):
    record["revision"] = secrets.token_hex(16)
    write_atomic(directory / PROFILE, json.dumps(record, sort_keys=True).encode("ascii"))


def system(*args, timeout=5):
    return subprocess.run(["/usr/bin/systemctl", *args], check=True,
                          capture_output=True, timeout=timeout)


def busy(record):
    if record["state"] != "switching":
        return False
    # Ignore a stale job after an interrupted shutdown or timeout.
    try:
        return system("show", SWITCH, "-p", "ActiveState", "--value").stdout.strip() in (
            b"activating", b"active", b"deactivating")
    except (OSError, subprocess.SubprocessError):
        return True


def installed(directory):
    return (directory.parent / "systemd/system" / SWITCH).is_file()


def has_original(directory, record):
    if "original" in record:
        return record["original"] is not None
    return os.path.lexists(directory.parent / "credstore.encrypted/dmr-sip-line")


def view(directory):
    record = load(directory)
    available = installed(directory)
    rows = [dict(item["label"], id=key) for key,item in record["accounts"].items()]
    state = record["state"]
    if state == "switching" and not busy(record):
        state = "failed"
    legacy = has_original(directory, record)
    return {"state":state, "has_original":legacy, "active":record.get("active","original" if legacy else None), "accounts":rows, "installed":available, "limit":len(SLOTS),
            "revision":record.get("revision"), "target":record.get("target")}


def edit(controller, data):
    directory = controller.root
    record = load(directory)
    accounts = record["accounts"]
    if busy(record):
        raise ValueError("线路正在切换，请等待。")
    if not isinstance(data, dict) or data.get("revision") != record.get("revision"):
        raise ValueError("线路配置已变化，请刷新。")
    action = data.get("action")
    key = data.get("id")
    if action == "save" and set(data) == {"action","revision","profile","name"}:
        name = data["name"]
        if not isinstance(name,str) or not name.isprintable() or len(name)>32:
            raise ValueError("请检查账号备注。")
        label, raw = encode(data["profile"])
        key = next((s for s in SLOTS if s not in accounts), None)
        if key is None:
            raise ValueError("已达到账号数量上限。")
        identity = [label["server"], label["port"], label["domain"], data["profile"]["username"]]
        fingerprint = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        if any(item["fingerprint"] == fingerprint for item in accounts.values()):
            raise ValueError("此账号已保存。更换密码请先停用并删除旧账号。")
        accounts[key] = {"label":dict(label,name=name.strip()), "sealed":seal(raw),
                         "fingerprint":fingerprint}
        record.update(state="saved", target=key)
    elif (set(data) == {"action","revision","id"} and isinstance(key,str)
          and (key in accounts or (key == "original" and has_original(directory,record))) and action in ("enable","disable","delete")):
        ready = installed(directory) and not controller.dry_run
        active = record.get("active","original")
        if action == "delete" and key in accounts:
            if active == key:
                raise ValueError("请先停用此线路。")
            del accounts[key]
            record.update(state="deleted",target=None)
        elif ready and (action == "enable" or (action == "disable" and key == active)):
            status = line_status(controller.maintenance_root)
            if status["state"] not in ("standby","offline","stopped") or status["autostart"] is None:
                raise ValueError("请等待线路空闲。")
            if action == "enable" and key == active and status["state"] == "standby":
                raise ValueError("当前操作不可用。")
            record.update(state="switching",target=key,action=action)
            store(directory,record)
            try:
                system("start","--no-block",SWITCH)
            except (OSError,subprocess.SubprocessError):
                record.update(state="failed")
                store(directory,record)
                raise ValueError("未能启动切换服务。") from None
            return {"ok":True,"account":view(directory)}
        else:
            raise ValueError("当前操作不可用。")
    else:
        raise ValueError("当前操作不可用。")
    store(directory,record)
    return {"ok":True,"account":view(directory)}


def restart(root):
    try:
        subprocess.run(["/usr/bin/systemctl","restart",LINE], check=True,
                       capture_output=True,timeout=40)
        until = time.monotonic()+24
        while time.monotonic() < until:
            state = line_status(root)["state"]
            if state == "standby":
                return True
            if state == "stopped":
                break
            time.sleep(.5)
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def switch(root):
    directory = root / "etc/mmdvm-dmr"
    record = load(directory)
    if record["state"] != "switching":
        return
    dest = root / "etc/credstore.encrypted/dmr-sip-line"
    selected = record.get("active","original")
    key = record["target"]
    record["state"] = "failed"
    try:
        status = line_status(root)
        if status["state"] not in ("standby","offline","stopped") or status["autostart"] is None:
            return
        if "original" not in record:
            if not os.path.lexists(dest):
                if status["state"] != "stopped" or status["autostart"] or key == "original":
                    return
                record["original"] = None
                record["active"] = selected = None
            else:
                record["original"] = read_file(dest,8192)+"\n"
            store(directory,dict(record,state="switching"))

        def credential(slot):
            value = record["original"] if slot in (None,"original") else record["accounts"][slot]["sealed"]
            return None if value is None else value.encode("ascii")

        def restore(value):
            if value is None:
                dest.unlink(missing_ok=True)
            else:
                write_atomic(dest,value)

        if key == "original" and record["original"] is None:
            return
        if selected is None and record["original"] is None and (
                status["state"] != "stopped" or status["autostart"] or os.path.lexists(dest)):
            return

        if record["action"] == "disable" and selected == key:
            system("disable","--now",LINE,timeout=45)
            restore(credential(None))
            record.update(active=None,state="disabled")
        elif record["action"] == "enable":
            previous = credential(selected)
            write_atomic(dest,credential(key))
            try:
                if restart(root):
                    if not status["autostart"]:
                        system("enable",LINE,timeout=15)
                    record.update(active=key,state="applied")
                    return
            finally:
                if record["state"] != "applied":
                    restore(previous)
                    if status["state"] == "stopped":
                        system("stop",LINE,timeout=40)
                        record.update(state="not-registered")
                    elif restart(root):
                        record.update(state="restored")
    finally:
        store(directory,record)


if __name__ == "__main__":
    from .maintenance import configuration_lock
    if os.geteuid() != 0:
        raise SystemExit(1)
    with configuration_lock(Path("/run/lock/dmr-updates.lock"),timeout=60):
        switch(Path("/"))
