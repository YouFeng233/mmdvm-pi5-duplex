"""Local Unix-socket bridge; fixed operations, validated settings, rollback."""
import argparse
try:
    import grp
except ImportError:  # Windows preview only; production controller runs on Linux.
    grp = None
import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import tempfile
from .settings import DEFAULTS, public_settings, render, validate, oled_config
from .maintenance import serialized_configuration, configuration_write
from . import __version__

SOCKET_PATH = "/run/dmr-control/control.sock"

def request(operation, settings=None, socket_path=SOCKET_PATH):
    payload = {"operation": operation}
    if settings is not None:
        payload["settings"] = settings
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        timeouts = {"privacy_apply": 150, "wifi_apply": 80, "recording_apply": 75, "remote_cloudflare": 65}
        client.settimeout(timeouts.get(operation, 40))
        client.connect(str(socket_path))
        client.sendall(json.dumps(payload).encode() + b"\n")
        data = b""
        while b"\n" not in data and len(data) < 65536:
            part = client.recv(8192)
            if not part:
                break
            data += part
    if b"\n" not in data:
        raise ConnectionError("配置服务响应中断")
    try:
        result = json.loads(data)
    except ValueError:
        raise ConnectionError("配置服务响应无效") from None
    if not isinstance(result, dict):
        raise ConnectionError("配置服务响应无效")
    return result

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
    configuration_read_operations = frozenset(('maintenance_capabilities', 'privacy_status',
        'public_preferences', 'remote_status', 'sip_status', 'wifi_status', 'ids_status', 'diagnostics', 'get', 'update_status', 'recording_status'))
    @property
    def maintenance_root(self):
        return self.root.parent.parent

    def __init__(self, root=Path("/etc/mmdvm-dmr"), dry_run=False, status_path=Path("/run/dmr-oled/status.json")):
        self.status_path = Path(status_path)
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.dry_run = dry_run
        self._privacy_manager = None
        if os.path.lexists(self.root / '.RFPrivacy.pending'):
            if self.dry_run:
                self.privacy.recover()
            else:
                with configuration_write(self.maintenance_root):
                    self.privacy.recover()
    def _initial_contacts(self,first_setup):
        result={"requested":False,"deferred":False}
        if not first_setup or self.dry_run:return result
        try:
            # Enqueue only: downloading must not delay or roll back radio setup.
            subprocess.run(["systemctl","start","--no-block","dmr-ids-update.service"],check=True,capture_output=True,timeout=5)
            result["requested"]=True
        except (OSError,subprocess.SubprocessError):
            result["deferred"]=True
        return result

    @property
    def privacy(self):
        if self._privacy_manager is None:
            from .privacy import PrivacyManager
            self._privacy_manager = PrivacyManager(self.root, self.dry_run)
        return self._privacy_manager
    def load(self):
        path = self.root / "settings.json"
        return {**DEFAULTS, **(json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {})}
    @serialized_configuration
    def execute(self, message):
        if not isinstance(message, dict) or set(message) - {"operation", "settings"}:
            raise ValueError("不支持的控制请求")
        operation = message.get("operation")
        if operation in ('remote_status', 'remote_cloudflare'):
            from .remote import RemoteConfig
            remote = RemoteConfig(self.maintenance_root, self.dry_run)
            if operation == 'remote_status' and 'settings' not in message:
                return remote.connector_status()
            data = message.get('settings')
            if operation != 'remote_cloudflare' or not isinstance(data, dict) or set(data) != {'token'}:
                raise ValueError('请求格式错误')
            if self.dry_run or not remote.path('/usr/bin/cloudflared').is_file():
                raise ValueError('此系统未安装 Cloudflare 连接器')
            try:
                remote.configure_cloudflare(data['token'])
                return remote.connector_status()
            except (OSError, subprocess.SubprocessError):
                raise OSError('无法启动 Cloudflare 连接器') from None
        if operation == 'sip_account':
            from .sip_account import edit
            return edit(self, message.get('settings'))
        if operation == 'sip_status' and 'settings' not in message:
            from .sip_panel import status
            return status(self)
        if operation == 'sip_handsets' and isinstance(message.get('settings'), dict):
            from .sip_panel import handsets
            return {"ok": True, "handsets": handsets(self,message['settings'])}
        if operation == 'sip_preset' and isinstance(message.get('settings'), dict):
            from .sip_panel import presets
            return {"ok": True, "presets": presets(self.root, message['settings'])}
        if operation in ('recording_status','recording_apply'):
            if self.dry_run:
                if operation=='recording_apply':raise ValueError('模拟控制器不启动录音')
                from .recording_config import DEFAULTS as recording_defaults
                return {'ok':True,'installed':False,'ready':False,'configuration':recording_defaults,
                        'previous_directories':[],'warning':'录音组件尚未安装'}
            from .recording_manager import Manager
            manager=Manager(self.maintenance_root,dry_run=self.dry_run)
            if operation=='recording_status':
                if message.get('settings'):raise ValueError('录音状态请求无效')
                return manager.status()
            return manager.apply(message.get('settings'))
        if isinstance(operation,str) and operation.startswith('power_'):
            if self.dry_run:return {'ok':False,'error':'模拟控制器不执行电源操作'}
            from .power import Power
            power=Power(self.maintenance_root);data=message.get('settings') or {}
            if operation=='power_status' and not data:return power.status()
            if operation=='power_prepare' and data=={}:return power.prepare()
            if operation=='power_reboot' and isinstance(data,dict) and set(data)=={'confirmation'}:return power.queue(data['confirmation'])
            if operation=='power_recovery' and isinstance(data,dict) and set(data)=={'receipt'}:
                from .power import ReceiptError
                try:return power.recovery(data['receipt'])
                except ReceiptError:
                    return {'ok':False,'invalid_receipt':True,'error':'恢复凭证无效或已过期'}
            raise ValueError('电源请求字段无效')
        if operation == "maintenance_capabilities":
            from .remote import RemoteConfig
            from .recording_component import maintenance_guard
            recording_safe=maintenance_guard(self.maintenance_root)
            return {"ok": True, "configuration_lock_schema": 1, "update_write_guard_schema": 1 if recording_safe else 0,
                    "remote_configuration_lock_schema": RemoteConfig.configuration_lock_schema,
                    "remote_write_guard_schema": RemoteConfig.update_write_guard_schema,
                    "application_version": __version__}
        if isinstance(operation,str) and operation.startswith('update_upload_'):
            if self.dry_run:return {'ok':False,'error':'模拟模式不接收升级文件'}
            from .update_upload import handle
            return handle(self.maintenance_root,operation.removeprefix('update_upload_'),message.get('settings'))
        if isinstance(operation,str) and operation.startswith('update_system_'):
            if self.dry_run:return {'ok':False,'error':'模拟模式不执行系统维护'}
            from .update_admin import queue_system
            return queue_system(self.maintenance_root,operation.removeprefix('update_system_'),message.get('settings'))
        if operation in ('update_status','update_install','update_fetch'):
            if self.dry_run:
                return {'ok':True,'schema':1,'current_version':__version__,'runtime_ready':False,
                        'trust_ready':False,'service_ready':False,'can_install':False,'channel_ready':False,'channel_name':None,'fetch_ready':False,'fetch_state':'unavailable','fetch_result':None,'can_fetch':False,'state':'idle','phase':'idle','staged':[],'last_result':None} if operation=='update_status' else {'ok':False,'error':'更新组件尚未就绪，或有任务需要恢复'}
            from .update_admin import status, queue_install, queue_fetch
            if operation=='update_status':
                result=status(self.maintenance_root)
                from .diagnostics import modem_status
                result['device']['modem_firmware']=modem_status(self.load()).get('description')
                return result
            return (queue_fetch if operation=='update_fetch' else queue_install)(self.maintenance_root,message.get('settings'))
        if operation in ("privacy_status", "privacy_apply"):
            return self.privacy.status() if operation == "privacy_status" else self.privacy.apply(message.get("settings"))
        if operation == "public_preferences":
            language = self.load().get("ui_language", "zh-CN")
            return {"ok": True, "ui_language": language if language in ("zh-CN", "en") else "zh-CN"}
        if operation=="wifi_enable":
            from .wifi_country import validate_country
            from .wifi import status
            data=message.get("settings")
            if not isinstance(data,dict) or set(data)!={"country"}:raise ValueError("无线地区配置字段错误")
            country=validate_country(data["country"])
            if self.dry_run:return {"ok":True,"dry_run":True,"country":country,"networks":[],"devices":[],"radio_enabled":True}
            path=self.root/"WifiCountry.json";old=path.read_bytes() if path.exists() else None
            try:
                write_atomic(path,(json.dumps({"country":country})+"\n").encode(),0o600)
                subprocess.run(["systemctl","restart","dmr-wifi-country.service"],check=True,capture_output=True,timeout=20)
            except (OSError,subprocess.SubprocessError):
                if old is None:path.unlink(missing_ok=True)
                else:write_atomic(path,old,0o600)
                raise ValueError("无线启用失败，地区配置已恢复") from None
            return status()
        if operation in ("wifi_status","wifi_scan","wifi_apply"):
            from . import wifi
            if self.dry_run:
                if operation=="wifi_apply":wifi.validate(message.get("settings"))
                return {"ok":True,"dry_run":True,"networks":[],"devices":[]}
            if operation=="wifi_status":return wifi.status()
            return wifi.scan() if operation=="wifi_scan" else wifi.connect(message.get("settings"))
        if operation in ("ids_status","ids_update"):
            from .update_ids import metadata
            info=metadata(Path("/var/lib/dmr-ids"))
            statuses=[]
            if not self.dry_run:
                for unit in ("dmr-ids-update.service","dmr-ids-refresh.service"):
                    status=subprocess.run(["systemctl","show",unit,"--property=ActiveState","--property=SubState","--property=Result"],capture_output=True,text=True,timeout=3)
                    statuses.append(dict(line.split("=",1) for line in status.stdout.splitlines() if "=" in line))
            retry_scheduled=any(item.get("SubState")=="auto-restart" for item in statuses)
            busy=any(item.get("ActiveState") in ("active","activating") and item.get("SubState")!="auto-restart" for item in statuses)
            if operation=="ids_update" and not self.dry_run and not busy:
                subprocess.run(["systemctl","start","--no-block","dmr-ids-refresh.service"],check=True,capture_output=True,timeout=5)
            return {"ok":True,"metadata":info,"requested":operation=="ids_update", "updating":busy,"retry_scheduled":retry_scheduled,
                    "last_failed":any(item.get("Result") not in (None,"success") for item in statuses)}
        if operation == "diagnostics":
            from .diagnostics import modem_status
            return {"ok": True, "modem": modem_status(self.load())}
        if operation == "get":
            try:
                oled_status = json.loads(self.status_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                oled_status = {"state":"unknown","message":"等待 OLED 服务状态"}
            return {"ok": True, "settings": public_settings(self.load()), "configured": (self.root / "configured").is_file(), "oled_status": oled_status, "uart_present": Path(self.load()["uart_port"]).is_char_device()}
        if operation != "apply":
            raise ValueError("不支持的控制操作")
        previous = self.load()
        settings = validate(message.get("settings"), previous)
        from .sip_route import enabled as sip_route_enabled
        files = render(settings, sip_route=sip_route_enabled(self.root))
        if (self.root / 'Privacy.json').exists() or os.path.lexists(self.root / '.RFPrivacy.pending'):
            files['Host.ini'] = self.privacy.decorate_host(files['Host.ini'])
        files["OLED.json"] = json.dumps(oled_config(settings), ensure_ascii=False, indent=2) + "\n"
        files["Fan.json"] = json.dumps({"profile":settings["fan_profile"]})+"\n"
        files["settings.json"] = json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
        files["configured"] = "configured\n"
        old = {name: (self.root / name).read_bytes() if (self.root / name).exists() else None for name in files}
        radio_changed = any(old[name] != files[name].encode() for name in ("Host.ini","Gateway.ini")) or old["configured"] is None
        oled_changed = old["OLED.json"] != files["OLED.json"].encode() and (settings["oled_model"] != "off" or previous["oled_model"] != "off")
        fan_changed = previous["fan_profile"] != settings["fan_profile"] or old["Fan.json"] is None
        services = (["mmdvm-dmr-gateway.service","mmdvm-dmr-host.service"] if radio_changed else []) + (["dmr-oled.service"] if oled_changed else []) + (["dmr-fan.service"] if fan_changed else [])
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
        contacts=self._initial_contacts(old["configured"] is None)
        return {"ok": True, "settings": public_settings(settings), "dry_run": self.dry_run, "radio_restarted": radio_changed, "oled_restarted": oled_changed, "fan_applied": fan_changed, "contacts_update":contacts}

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
                    logging.exception("Local controller operation failed")
                    result = {"ok": False, "error": "控制服务发生错误"}
                try:connection.sendall(json.dumps(result, ensure_ascii=False).encode() + b"\n")
                except OSError:
                    # A timed-out/disconnected client does not cancel an
                    # accepted operation. Keep its result and serve the next
                    # request; never retry it or terminate the controller.
                    continue

if __name__ == "__main__":
    main()
