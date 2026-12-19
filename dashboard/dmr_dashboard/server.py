"""Local, read-only DMR dashboard. Configuration/actions are separate services."""
import argparse
import json
import logging
import mimetypes
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
import hmac
import ipaddress
import socket
from .auth import Auth, AuthError
from urllib.parse import urlsplit
from .state import State
from . import __version__

STATIC = Path(__file__).parent / "static"

def time_status():
    try:
        result = subprocess.run(["timedatectl", "show", "--property=Timezone", "--property=NTPSynchronized", "--property=NTP"], capture_output=True, text=True, timeout=2, check=True)
        values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        return {"timezone": values.get("Timezone", "UTC"), "ntp_enabled": values.get("NTP") == "yes",
                "ntp_synchronized": values.get("NTPSynchronized") == "yes"}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"timezone": "UTC", "ntp_enabled": None, "ntp_synchronized": None}

def local_addresses():
    try:
        result = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=2)
        return [str(address) for value in result.stdout.split() if (address := ipaddress.ip_address(value)).version == 4 and not address.is_loopback and not address.is_link_local]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def fan_status():
    result = {}
    for path in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            if path.joinpath("name").read_text().strip() in ("pwmfan", "pwm-fan"):
                result["fan_rpm"] = int(path.joinpath("fan1_input").read_text())
        except (OSError, ValueError):
            pass
    for path in Path("/sys/class/thermal").glob("cooling_device*"):
        try:
            if path.joinpath("type").read_text().strip() == "pwm-fan":
                result["fan_state"] = int(path.joinpath("cur_state").read_text())
                result["fan_max_state"] = int(path.joinpath("max_state").read_text())
        except (OSError, ValueError):
            pass
    return result


def health(state, stop):
    while not stop.is_set():
        services = {}
        for name, unit in (("host", "mmdvm-dmr-host.service"), ("gateway", "mmdvm-dmr-gateway.service")):
            try:
                result = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, timeout=2)
                services[name] = result.stdout.strip() or "unknown"
            except (OSError, subprocess.TimeoutExpired):
                services[name] = "unknown"
        try:
            temp = float(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
        except (OSError, ValueError):
            temp = None
        disk = shutil.disk_usage(state.db_path.parent)
        clock_status = time_status()
        try:
            from .control import request as control_request
            diagnostic = control_request("diagnostics")
        except (OSError, ValueError):
            diagnostic = {}

        with state.lock:
            state.services = services
            if diagnostic.get("ok"):
                state.modem = diagnostic["modem"]
            state.system = {"architecture": platform.machine(), "kernel": platform.release(),
                            "dashboard_version": __version__, "temperature": temp,
                            "disk_free": disk.free, "disk_total": disk.total, **clock_status, **fan_status(), "ip_addresses": local_addresses()}
        stop.wait(5)

def demo(state, stop):
    from datetime import datetime, timezone
    state.broker_connection(True)
    with state.lock:
        state.services = {"host": "active", "gateway": "active"}
        state.system = {"architecture": platform.machine(), "kernel": platform.release(),
                        "dashboard_version": __version__, "temperature": None, "timezone": "Australia/Perth", "ntp_synchronized": None}
    def stamp(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat()
    state.ingest("dmr-gateway/json", json.dumps({"link": {"action": "linking", "network": "BrandMeister · 模拟", "reason": "network"}}))
    state.ingest("dmr-host/json", json.dumps({"Modem": {"open": True, "description": "虚拟 modem · 不连接射频板", "connection": "null"}}))
    base = time.time() - 1800
    for i in range(20):
        slot = i % 2 + 1
        at = base + i * 70
        state.ingest("dmr-host/json", json.dumps({"DMR": {"timestamp": stamp(at), "action": "start",
                     "slot": slot, "src_id": 1000001 + i % 3, "src_info": ["TEST1", "TEST2", "TEST3"][i % 3],
                     "dst_id": 91 if slot == 1 else 46001, "source": "network" if i % 3 else "rf", "group": "yes"}}))
        state.ingest("dmr-host/json", json.dumps({"DMR": {"timestamp": stamp(at + 12), "action": "end", "slot": slot, "duration": 12, "ber": 0.2, "loss": 0}}))
    while not stop.is_set():
        for slot in (1, 2):
            at = time.time()
            state.ingest("dmr-host/json", json.dumps({"DMR": {"timestamp": stamp(at), "action": "start",
                         "slot": slot, "src_id": 1000000 + slot, "src_info": "TEST" + str(slot),
                         "dst_id": 91 if slot == 1 else 46001, "source": "network" if slot == 1 else "rf", "group": "yes"}}))
        if stop.wait(12):
            return
        for slot in (1, 2):
            state.ingest("dmr-host/json", json.dumps({"DMR": {"timestamp": stamp(time.time()), "action": "end",
                         "slot": slot, "duration": 12, "ber": 0.1, "loss": 0}}))
        stop.wait(7)

LAN_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
    "127.0.0.0/8", "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10"))

def lan_address(value):
    try:
        address = ipaddress.ip_address(value)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return any(address.version == network.version and address in network for network in LAN_NETWORKS)
    except ValueError:
        return False

ADMIN_PAGES = {
    "/settings": "settings.html",
    "/setup": "settings.html",
    "/recordings": "recordings.html",
    "/settings/recording": "recording-settings.html",
    "/settings/updates": "updates.html",
    "/settings/sip": "sip.html",
    "/settings/power": "power.html",
    "/settings/remote": "remote.html",
}


def admin_page(route, controller, *, authenticated):
    """Guest responses and the setup wizard never contain the admin links."""
    page = (STATIC / ADMIN_PAGES[route]).read_text(encoding="utf-8")
    header = (STATIC / "admin-header.html").read_text(encoding="utf-8")
    menu = ""
    if authenticated and route != "/setup":
        menu = (STATIC / "admin-nav.html").read_text(encoding="utf-8")
        link = f'href="{route}"'
        menu = menu.replace(link, link + ' aria-current="page"', 1)
    if not authenticated:
        page = page.replace("<main>", '<main class="admin-guest">', 1)
    header = header.replace("<!-- admin-nav -->", menu, 1)
    return localize_page(page.replace("<!-- admin-header -->", header, 1), controller)


def localize_page(page, controller):
    language = "zh-CN"
    if controller:
        try:
            prefs = controller("public_preferences")
            if isinstance(prefs, dict) and prefs.get("ui_language") in ("zh-CN", "en"):
                language = prefs["ui_language"]
        except (OSError, ValueError):
            pass
    return page.replace('<html lang="zh-CN">', '<html lang="'+language+'" data-default-language="'+language+'">', 1)


def handler(state, auth=None, public_origin=None, controller=None, allow_lan_admin=False, masters=None, recordings=None):
    trusted_origins = {public_origin} if isinstance(public_origin, str) else set(public_origin or [])
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)
        def cookie_token(self):
            try:
                cookies = SimpleCookie(self.headers.get("Cookie", ""))
                return cookies["dmr_session"].value if "dmr_session" in cookies else ""
            except Exception:
                return ""
        def json_response(self, data, status=200, cookie=None):
            self.send_data(json.dumps(data, ensure_ascii=False, allow_nan=False).encode(),
                           "application/json; charset=utf-8", status, cookie)
        def allowed_lan_origin(self):
            if not allow_lan_admin or self.client_address[0] not in ("127.0.0.1", "::1"):
                return False
            origin = urlsplit(self.headers.get("Origin", ""))
            hostname = origin.hostname or ""
            local_names = {socket.gethostname().lower(), socket.gethostname().lower() + ".local"}
            return bool(origin.scheme == "http" and not origin.username and not origin.password
                and origin.netloc == self.headers.get("Host")
                and self.headers.get("X-Forwarded-Proto") == "http"
                and lan_address(self.headers.get("X-DMR-LAN-Client", ""))
                and (hostname.lower() in local_names or lan_address(hostname)))
        def allowed_origin(self):
            origin = self.headers.get("Origin", "")
            parsed = urlsplit(origin)
            if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost") and self.client_address[0] in ("127.0.0.1", "::1"):
                return parsed.netloc == self.headers.get("Host") and (not self.headers.get("X-DMR-LAN-Client") or (allow_lan_admin and lan_address(self.headers["X-DMR-LAN-Client"])))
            if self.allowed_lan_origin():
                return True
            return bool(origin in trusted_origins and
                        self.client_address[0] in ("127.0.0.1", "::1") and
                        self.headers.get("X-Forwarded-Proto") == "https")
        def do_GET(self):
            path = urlsplit(self.path).path
            from .recording_web import handles as recording_handles,serve as recording_serve
            if recording_handles(path):
                return recording_serve(self,auth,recordings,identities=state.identities)
            if path == "/api/health":
                return self.json_response({"status":"ready", "application_version":__version__})
            from .monitor_proxy import handles,serve
            if handles(path):
                return serve(self,auth)
            if path == "/api/session":
                if auth is None:
                    return self.json_response({"error": "认证服务未配置"}, 503)
                session = auth.session(self.cookie_token())
                return self.json_response({"authenticated": bool(session),
                    "setup_required": auth.needs_setup(),
                    "lan_setup_enabled": bool(allow_lan_admin),
                    "csrf": session["csrf"] if session else ""})
            if path in ("/api/sip", "/api/remote", "/api/wifi", "/api/contacts", "/api/privacy", "/api/updates", "/api/power", "/api/recording/settings"):
                if auth is None or not auth.session(self.cookie_token()):
                    return self.json_response({"error":"请先登录"},401)
                try:
                    result=controller({"/api/sip":"sip_status","/api/remote":"remote_status","/api/wifi":"wifi_status","/api/contacts":"ids_status","/api/privacy":"privacy_status","/api/updates":"update_status","/api/power":"power_status","/api/recording/settings":"recording_status"}[path]) if controller else {"ok":False,"error":"配置服务未启动"}
                    return self.json_response(result,200 if result.get("ok") else 503)
                except (OSError,ValueError):return self.json_response({"error":"本机服务不可用"},503)
            if path == "/api/masters":
                if auth is None or not auth.session(self.cookie_token()):
                    return self.json_response({"error": "请先登录"}, 401)
                return self.json_response(masters.snapshot() if masters else {"masters": [], "updated": None, "measuring": False})
            route = path.removesuffix("/")
            if route in ADMIN_PAGES:
                authenticated = bool(auth and auth.session(self.cookie_token()))
                page = admin_page(route, controller, authenticated=authenticated)
                return self.send_data(page.encode(), "text/html; charset=utf-8")
            if path == "/api/settings":
                if auth is None or not auth.session(self.cookie_token()):
                    return self.json_response({"error": "请先登录"}, 401)
                try:
                    result = controller("get") if controller else {"ok": False, "error": "本机配置服务尚未启动"}
                except (OSError, ValueError):
                    result = {"ok": False, "error": "无法连接本机配置服务"}
                return self.json_response(result, 200 if result.get("ok") else 503)
            if path == "/api/state":
                return self.send_data(json.dumps(state.snapshot(), ensure_ascii=False, allow_nan=False).encode(), "application/json; charset=utf-8")
            if path in ("/", "/dashboard", "/dashboard/", "/screen", "/screen/"):
                page = localize_page((STATIC / "index.html").read_text(encoding="utf-8"), controller)
                if path.rstrip("/") == "/screen":
                    page = page.replace("<body>", '<body class="screen">')
                    page = page.replace("</head>", '<link rel="stylesheet" href="/screen.css"></head>')
                    page = page.replace('href="/screen" class="view-switch">屏幕模式',
                                        'href="/dashboard" class="view-switch">完整面板')
                return self.send_data(page.encode(), "text/html; charset=utf-8")
            if re.fullmatch(r"/flags/[a-z]{2}\.svg", path):
                file=STATIC/path.lstrip("/")
                if file.is_file():return self.send_data(file.read_bytes(),"image/svg+xml")
                self.send_error(404);return
            assets = {"/remote.js":"remote.js","/sip.js":"sip.js","/sip.css":"sip.css","/admin-session.js":"admin-session.js","/recording-archive.js":"recording-archive.js","/recording-settings.js":"recording-settings.js","/recordings.js":"recordings.js","/recordings.css":"recordings.css","/power.js":"power.js","/updates.js":"updates.js","/updates.css":"updates.css","/i18n.js":"i18n.js", "/country-codes.json":"country-codes.json","/settings.js": "settings.js", "/settings.css": "settings.css", "/app.css": "app.css", "/classic.css": "classic.css", "/screen.css": "screen.css", "/app.js": "app.js", "/fonts/Inconsolata.ttf": "fonts/Inconsolata.ttf", "/fonts/SourceSansPro-Regular.ttf": "fonts/SourceSansPro-Regular.ttf", "/fonts/SourceSansPro-Semibold.ttf": "fonts/SourceSansPro-Semibold.ttf", "/fonts/SourceSansPro-Bold.ttf": "fonts/SourceSansPro-Bold.ttf"}
            if path not in assets:
                self.send_error(404)
                return
            file = STATIC / assets[path]
            self.send_data(file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream")
        def do_HEAD(self):
            from .recording_web import handles,serve
            if handles(urlsplit(self.path).path):return serve(self,auth,recordings,head=True,identities=state.identities)
            self.send_error(405)
        def do_POST(self):
            if auth is None:
                return self.json_response({"error": "认证服务未配置"}, 503)
            if not self.allowed_origin():
                return self.json_response({"error": "管理操作需要受信任的本机、局域网或 HTTPS 入口"}, 403)
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.json_response({"error": "只接受 JSON"}, 415)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 8192:
                    return self.json_response({"error": "请求大小无效"}, 413)
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError()
            except (ValueError, OSError):
                return self.json_response({"error": "请求格式错误"}, 400)
            path = urlsplit(self.path).path
            try:
                if path == "/api/bootstrap":
                    if urlsplit(self.headers.get("Origin", "")).hostname not in ("127.0.0.1", "localhost") and not self.allowed_lan_origin():
                        return self.json_response({"error": "首次创建管理员需要在本机或可信局域网进行"}, 403)
                    auth.bootstrap(data.get("username"), data.get("password"))
                    return self.json_response({"ok": True})
                if path == "/api/login":
                    token, csrf = auth.login(data.get("username"), data.get("password"), self.client_address[0])
                    secure = "; Secure" if self.headers.get("Origin", "").startswith("https://") else ""
                    cookie = "dmr_session=" + token + "; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800" + secure
                    return self.json_response({"ok": True, "csrf": csrf}, cookie=cookie)
                if path == '/api/power/recovery':
                    if set(data)!={'receipt'}:return self.json_response({'error':'恢复请求无效'},400)
                    try:result=controller('power_recovery',data) if controller else {'ok':False}
                    except ValueError:return self.json_response({'error':'恢复凭证无效或已过期'},400)
                    except OSError:return self.json_response({'error':'设备仍在恢复，请稍后'},503)
                    return self.json_response(result,200 if result.get('ok') else 400 if result.get('invalid_receipt') is True else 503)
                session = auth.session(self.cookie_token())
                if not session:
                    return self.json_response({"error": "请先登录"}, 401)
                if not hmac.compare_digest(self.headers.get("X-DMR-CSRF", ""), session["csrf"]):
                    return self.json_response({"error": "验证已过期，请重新打开设置"}, 403)
                operations={"/api/sip/handsets":"sip_handsets","/api/sip/account":"sip_account","/api/sip/preset":"sip_preset","/api/recording/settings":"recording_apply",**{"/api/power/"+action:"power_"+action for action in ("prepare","reboot")},**{"/api/updates/upload/"+action:"update_upload_"+action for action in ("begin","chunk","finish","cancel")},**{"/api/updates/system/"+action:"update_system_"+action for action in ("plan","install","reboot")},"/api/updates/fetch":"update_fetch","/api/updates/install":"update_install","/api/privacy":"privacy_apply","/api/wifi/enable":"wifi_enable","/api/wifi/scan":"wifi_scan","/api/wifi":"wifi_apply","/api/contacts/update":"ids_update"}
                if path == "/api/remote/cloudflare":
                    # The public Tunnel hostname is never a credential setup origin.
                    host = urlsplit(self.headers.get("Origin", "")).hostname
                    if host not in ("localhost", "127.0.0.1") and not self.allowed_lan_origin():
                        return self.json_response({"error": "请从本机或可信局域网配置 Tunnel"}, 403)
                    operations[path] = "remote_cloudflare"
                if path in operations:
                    try:
                        result=controller(operations[path],data) if controller else {"ok":False,"error":"配置服务未启动"}
                    except ValueError as error:return self.json_response({"error":str(error)},400)
                    except OSError:return self.json_response({"error":"配置服务不可用"},503)
                    return self.json_response(result,200 if result.get("ok") else 400)
                if path == "/api/settings":
                    if controller is None:
                        return self.json_response({"error": "本机配置服务尚未启动"}, 503)
                    try:
                        result = controller("apply", data)
                    except ValueError as error:
                        return self.json_response({"error": str(error)}, 400)
                    except OSError:
                        return self.json_response({"error": "配置服务不可用或等待超时"}, 503)
                    return self.json_response(result, 200 if result.get("ok") else 400)
                if path == "/api/logout":
                    auth.logout(self.cookie_token())
                    return self.json_response({"ok": True}, cookie="dmr_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0")
                return self.json_response({"error": "此管理接口尚未实现"}, 404)
            except AuthError as exc:
                return self.json_response({"error": str(exc)}, 400)
        def send_data(self, data, content_type, status=200, cookie=None):
            self.send_response(status)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400" if content_type=="image/svg+xml" else "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)
        def log_message(self, fmt, *args):
            if getattr(self, "path", "") != "/api/state":
                logging.info(fmt, *args)
    return Handler

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--database", type=Path, default=Path("/var/lib/dmr-dashboard/calls.sqlite"))
    parser.add_argument("--identities", type=Path)
    parser.add_argument("--identity-db", type=Path, default=Path("/var/lib/dmr-ids/current/identities.sqlite"))
    parser.add_argument("--mqtt-host", default="127.0.0.1")
    parser.add_argument("--control-socket", default="/run/dmr-control/control.sock")
    parser.add_argument("--public-origin", action="append", default=[], help="Exact HTTPS origin of a trusted local reverse proxy; repeat for Tailscale and Cloudflare")
    parser.add_argument("--allow-lan-admin", action="store_true", help="Allow same-origin private-LAN management through the local trusted proxy")
    parser.add_argument("--demo", action="store_true", help="Synthetic calls only; no external DMR network connection")
    args = parser.parse_args()
    args.public_origin += [item.strip() for item in os.environ.get("DMR_PUBLIC_ORIGINS", "").split(",") if item.strip()]
    for origin in args.public_origin:
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
            parser.error("public origins must be exact HTTPS origins without a path")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args.database.parent.mkdir(parents=True, exist_ok=True)
    from .identities import IdentityLookup
    identities = json.loads(args.identities.read_text(encoding="utf-8")) if args.identities else IdentityLookup(args.identity_db)
    if args.demo and not args.identities:
        identities = {
            "1000001": {"callsign":"TEST1","name":"示例用户 一","city":"Perth","country":"Australia"},
            "1000002": {"callsign":"TEST2","name":"示例用户 二","city":"Shanghai","country":"China"},
            "1000003": {"callsign":"TEST3","name":"示例用户 三","city":"London","country":"United Kingdom"},
        }
    state = State(args.database, identities=identities, demo=args.demo)
    state.db_path = args.database
    stop = threading.Event()
    client = None
    if args.demo:
        threading.Thread(target=demo, args=(state, stop), daemon=True).start()
    else:
        from .mqtt import start
        client = start(state, args.mqtt_host)
        threading.Thread(target=health, args=(state, stop), daemon=True).start()
    from .masters import Masters
    masters = Masters(args.database.parent / "masters.json")
    if not args.demo:
        threading.Thread(target=masters.run, args=(stop,), daemon=True).start()
    auth = Auth(args.database.parent / "auth.sqlite")
    from .control import request as control_request
    controller = lambda operation, settings=None: control_request(operation, settings, args.control_socket)
    server = ThreadingHTTPServer((args.bind, args.port), handler(state, auth, args.public_origin, controller, args.allow_lan_admin or os.environ.get("DMR_ALLOW_LAN_ADMIN") == "1", masters))
    server.daemon_threads = True
    logging.info("DMR dashboard ready at http://%s:%s", args.bind, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        if client:
            client.disconnect()
            client.loop_stop()

if __name__ == "__main__":
    main()
