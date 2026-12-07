"""Local Unix-socket bridge; fixed operations, validated settings, rollback."""
import argparse
try:
    import grp
except ImportError:  # Windows preview only; production controller runs on Linux.
    grp = None
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
from .settings import DEFAULTS, public_settings, render, validate, oled_config

SOCKET_PATH = "/run/dmr-control/control.sock"

def request(operation, settings=None, socket_path=SOCKET_PATH):
    payload = {"operation": operation}
    if settings is not None:
        payload["settings"] = settings
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(40)
        client.connect(str(socket_path))
        client.sendall(json.dumps(payload).encode() + b"\n")
        data = b""
        while b"\n" not in data and len(data) < 65536:
            part = client.recv(8192)
            if not part:
                break
            data += part
    return json.loads(data)

def write_atomic(path, content, mode=0o600):
    fd, temporary = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

class Controller:
    def __init__(self, root=Path("/etc/mmdvm-dmr"), dry_run=False, status_path=Path("/run/dmr-oled/status.json")):
        self.status_path = Path(status_path)
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.dry_run = dry_run
    def load(self):
        path = self.root / "settings.json"
        return {**DEFAULTS, **(json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {})}
    def execute(self, message):
        if not isinstance(message, dict) or set(message) - {"operation", "settings"}:
            raise ValueError("不支持的控制请求")
        operation = message.get("operation")
        if operation == "diagnostics":
            from .diagnostics import modem_status
            return {"ok": True, "modem": modem_status(self.load())}
        if operation == "get":
            try:
                oled_status = json.loads(self.status_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                oled_status = {"state":"unknown","message":"等待 OLED 服务状态"}
            return {"ok": True, "settings": public_settings(self.load()), "oled_status": oled_status, "uart_present": Path(self.load()["uart_port"]).is_char_device()}
        if operation != "apply":
            raise ValueError("不支持的控制操作")
        previous = self.load()
        settings = validate(message.get("settings"), previous)
        files = render(settings)
        files["OLED.json"] = json.dumps(oled_config(settings), ensure_ascii=False, indent=2) + "\n"
        files["settings.json"] = json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
        files["configured"] = "configured\n"
        old = {name: (self.root / name).read_bytes() if (self.root / name).exists() else None for name in files}
        radio_changed = any(old[name] != files[name].encode() for name in ("Host.ini","Gateway.ini")) or old["configured"] is None
        oled_changed = old["OLED.json"] != files["OLED.json"].encode() and (settings["oled_model"] != "off" or previous["oled_model"] != "off")
        services = (["mmdvm-dmr-gateway.service","mmdvm-dmr-host.service"] if radio_changed else []) + (["dmr-oled.service"] if oled_changed else [])
        if not self.dry_run and radio_changed and not Path(settings["uart_port"]).exists():
            raise ValueError("指定的串口设备不存在；未应用配置")
        try:
            for name, content in files.items():
                write_atomic(self.root / name, content.encode(), 0o640 if name.endswith(".ini") or name=="OLED.json" else 0o600)
                if not self.dry_run and (name.endswith(".ini") or name=="OLED.json"):
                    os.chown(self.root / name, 0, grp.getgrnam("dmr-oled" if name=="OLED.json" else "mmdvm").gr_gid)
            if not self.dry_run:
                subprocess.run(["timedatectl", "set-timezone", settings["timezone"]], check=True, capture_output=True, timeout=10)
                if services:
                    subprocess.run(["systemctl", "restart", *services], check=True, capture_output=True, timeout=25)
                    subprocess.run(["systemctl", "is-active", "--quiet", *services], check=True, capture_output=True, timeout=5)
        except Exception:
            for name, content in old.items():
                if content is None:
                    (self.root / name).unlink(missing_ok=True)
                else:
                    write_atomic(self.root / name, content, 0o640 if name.endswith(".ini") or name=="OLED.json" else 0o600)
                    if not self.dry_run and (name.endswith(".ini") or name=="OLED.json"):
                        os.chown(self.root / name, 0, grp.getgrnam("dmr-oled" if name=="OLED.json" else "mmdvm").gr_gid)
            if not self.dry_run:
                previous = self.load()
                subprocess.run(["timedatectl", "set-timezone", previous["timezone"]], capture_output=True, timeout=10)
                if services:subprocess.run(["systemctl", "restart", *services], capture_output=True, timeout=25)
            raise ValueError("配置应用失败，已恢复之前的配置") from None
        return {"ok": True, "settings": public_settings(settings), "dry_run": self.dry_run, "radio_restarted": radio_changed, "oled_restarted": oled_changed}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/etc/mmdvm-dmr"))
    parser.add_argument("--socket", type=Path, default=Path(SOCKET_PATH))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.dry_run and getattr(os, "geteuid", lambda: -1)() != 0:
        parser.error("production controller requires root")
    args.socket.parent.mkdir(parents=True, exist_ok=True)
    if args.socket.exists():
        # Never remove a live daemon's socket.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            if probe.connect_ex(str(args.socket)) == 0:
                parser.error("control socket already in use")
        args.socket.unlink()
    controller = Controller(args.root, args.dry_run)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(args.socket))
        os.chmod(args.socket, 0o660)
        if not args.dry_run:
            os.chown(args.socket, 0, grp.getgrnam("dmr-dashboard").gr_gid)
        server.listen(8)
        while True:
            connection, _ = server.accept()
            with connection:
                connection.settimeout(5)
                try:
                    data = b""
                    while b"\n" not in data and len(data) <= 8192:
                        part = connection.recv(1024)
                        if not part:
                            break
                        data += part
                    if len(data) > 8192:
                        raise ValueError("控制请求过大")
                    result = controller.execute(json.loads(data))
                except (ValueError, OSError) as exc:
                    result = {"ok": False, "error": str(exc)}
                except Exception:
                    result = {"ok": False, "error": "控制服务发生错误"}
                connection.sendall(json.dumps(result, ensure_ascii=False).encode() + b"\n")

if __name__ == "__main__":
    main()
