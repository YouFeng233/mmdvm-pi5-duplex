import http.client
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from dmr_dashboard.auth import Auth
from dmr_dashboard.state import State
from dmr_dashboard.server import handler, lan_address


class LANTests(unittest.TestCase):
    def serve(self, allow=True, peer=None, controller=None, origins=()):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.state = State(root / "calls.sqlite")
        self.auth = Auth(root / "auth.sqlite")
        klass = handler(self.state, self.auth, controller=controller, allow_lan_admin=allow, public_origin=origins)
        if peer:
            class RemotePeer(klass):
                def setup(self):
                    super().setup()
                    self.client_address = (peer, self.client_address[1])
            klass = RemotePeer
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), klass)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.auth.db.close()
        self.state.close()
        self.temp.cleanup()

    def request(self, path, data=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        defaults = {"Host": "192.168.214.99", "Origin": "http://192.168.214.99",
                    "X-DMR-LAN-Client": "192.168.214.10", "X-Forwarded-Proto": "http",
                    "Content-Type": "application/json"}
        defaults.update(headers)
        connection.request("POST", path, json.dumps(data or {}), defaults)
        response = connection.getresponse()
        result = (response.status, dict(response.getheaders()), json.loads(response.read()))
        connection.close()
        return result

    def test_headless_bootstrap_login_and_csrf(self):
        self.serve()
        account = {"username": "webadmin", "password": "Independent-web-password"}
        self.assertEqual(self.request("/api/logout")[0], 401)
        self.assertEqual(self.request("/api/bootstrap", account)[0], 200)
        self.assertEqual(self.request("/api/bootstrap", account)[0], 400)
        status, headers, body = self.request("/api/login", account)
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual(self.request("/api/logout", Cookie=cookie)[0], 403)
        self.assertEqual(self.request("/api/logout", Cookie=cookie, **{"X-DMR-CSRF": body["csrf"]})[0], 200)

    def test_tunnel_binding_requires_lan_admin_and_csrf(self):
        calls = []
        def controller(operation, data=None):
            if operation == "remote_cloudflare":
                calls.append(data)
            return {"ok": True, "configured": True}

        public = "https://dmr.example.test"
        self.serve(controller=controller, origins=(public,))
        account = {"username": "webadmin", "password": "Independent-web-password"}
        self.auth.bootstrap(account["username"], account["password"])
        _, headers, session = self.request("/api/login", account)
        token = {"token": "A" * 80}
        path = "/api/remote/cloudflare"
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertEqual(self.request(path, token)[0], 401)
        self.assertEqual(self.request(path, token, Cookie=cookie)[0], 403)
        admin = {"Cookie": cookie, "X-DMR-CSRF": session["csrf"]}
        self.assertEqual(self.request(path, token, Host="dmr.example.test", Origin=public,
                                      **{"X-Forwarded-Proto": "https"}, **admin)[0], 403)
        self.assertEqual(calls, [])
        status, _, result = self.request(path, token, **admin)
        self.assertEqual(status, 200)
        self.assertEqual(calls, [token])
        self.assertNotIn(token["token"], json.dumps(result))

    def test_untrusted_clients_and_rebinding_cannot_claim_lan(self):
        self.serve()
        cases = [
            {"X-DMR-LAN-Client": "8.8.8.8"},
            {"X-DMR-LAN-Client": "192.0.2.3"},
            {"X-DMR-LAN-Client": ""},
            {"Host": "attacker.invalid", "Origin": "http://attacker.invalid"},
            {"Origin": "http://192.168.214.100"},
            {"X-Forwarded-Proto": "https"},
            {"Host": "localhost", "Origin": "http://localhost", "X-DMR-LAN-Client": "8.8.8.8"},
        ]
        for headers in cases:
            with self.subTest(headers=headers):
                self.assertEqual(self.request("/api/bootstrap", **headers)[0], 403)
        name = socket.gethostname().lower() + ".local"
        self.assertEqual(self.request("/api/logout", Host=name, Origin="http://" + name)[0], 401)

    def test_feature_is_off_unless_enabled(self):
        self.serve(allow=False)
        self.assertEqual(self.request("/api/bootstrap")[0], 403)

    def test_nonlocal_peer_cannot_forge_proxy_headers(self):
        self.serve(peer="192.168.214.10")
        self.assertEqual(self.request("/api/bootstrap")[0], 403)

    def test_explicit_private_ranges(self):
        for value in ("192.168.214.31", "100.100.1.2", "::ffff:192.168.1.2", "fe80::1", "fd00::1"):
            self.assertTrue(lan_address(value), value)
        for value in ("8.8.8.8", "192.0.2.1", "2001:db8::1", "0.0.0.0", "bad"):
            self.assertFalse(lan_address(value), value)
