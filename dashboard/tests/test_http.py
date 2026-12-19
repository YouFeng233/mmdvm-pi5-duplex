import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from dmr_dashboard.state import State
from dmr_dashboard.auth import Auth
from dmr_dashboard.server import handler
from dmr_dashboard.control import Controller

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.state = State(root / "calls.sqlite")
        self.auth = Auth(root / "auth.sqlite")
        self.controller = Controller(root / "config", dry_run=True)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.state, self.auth, controller=lambda op, data=None: self.controller.execute({"operation":op, **({"settings":data} if data is not None else {})})))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.origin = "http://127.0.0.1:" + str(self.port)
    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.auth.db.close()
        self.state.close()
        self.temp.cleanup()
    def request(self, method, path, data=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        head = {"Origin": self.origin, "Content-Type": "application/json"}
        head.update(headers or {})
        conn.request(method, path, body=json.dumps(data) if data is not None else None, headers=head)
        result = conn.getresponse()
        body = result.read()
        answer = (result.status, dict(result.getheaders()), body)
        conn.close()
        return answer
    def test_health_identifies_running_application(self):
        from dmr_dashboard import __version__
        status, headers, body = self.request('GET','/api/health')
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body),{'status':'ready','application_version':__version__})

    def test_worker_health_uses_actual_http_and_matching_controller_version(self):
        from http.client import HTTPConnection
        from unittest.mock import patch
        from dmr_dashboard import __version__, update_worker
        connect=lambda *args,**kwargs:HTTPConnection('127.0.0.1',self.port,timeout=2)
        probe=lambda:self.controller.execute({'operation':'maintenance_capabilities'})
        with patch.object(update_worker,'HTTPConnection',side_effect=connect),patch.object(update_worker,'controller_capabilities',side_effect=probe):
            self.assertTrue(update_worker.application_health(__version__,attempts=1))
            self.assertFalse(update_worker.application_health('UNEXPECTED-VERSION',attempts=1))
        wrong=probe();wrong['application_version']='WRONG-CONTROLLER'
        with patch.object(update_worker,'HTTPConnection',side_effect=connect),patch.object(update_worker,'controller_capabilities',return_value=wrong):
            self.assertFalse(update_worker.application_health(__version__,attempts=1))

    def test_public_state_and_unauthorized_writes(self):
        status, headers, body = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertNotIn(b"password", body)
        self.assertEqual(self.request("POST", "/api/settings", {})[0], 401)
        self.assertEqual(self.request("GET", "/../../etc/passwd")[0], 404)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
    def test_display_routes_share_data_but_have_distinct_presentations(self):
        for path in ("/", "/dashboard", "/dashboard/"):
            status, _, body = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertNotIn(b'<body class="screen">', body)
            self.assertIn(b'href="/screen"', body)
        for path in ("/screen", "/screen/"):
            status, headers, body = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertIn(b'<body class="screen">', body)
            self.assertIn(b'href="/screen.css"', body)
            self.assertIn(b'href="/dashboard"', body)
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.request("GET", "/screen.css")[0], 200)
        self.assertEqual(self.request("GET", "/classic.css")[0], 200)
        self.assertEqual(self.request("GET", "/fonts/Inconsolata.ttf")[2][:4], b"\x00\x01\x00\x00")
        self.assertEqual(self.request("GET", "/screen/api/settings")[0], 404)
        self.assertEqual(self.request("GET", "/api/settings")[0], 401)

    def test_private_sip_accounts(self):
        from unittest.mock import patch
        path = "/api/sip/account"
        profile = dict(provider="custom",username="test-user",auth="test-auth",password="test-pass",
                       server="pbx.example",domain="",port=5060,transport="udp")
        data = dict(action="save",revision=None,profile=profile,name="Home")
        self.assertEqual(self.request("POST",path,data)[0],401)
        admin = {"username":"admin", "password":"A-long-test-password"}
        self.request("POST","/api/bootstrap",admin)
        _, headers, body = self.request("POST","/api/login",admin)
        cookie = {"Cookie":headers["Set-Cookie"].split(";")[0]}
        self.assertEqual(self.request("POST",path,data,cookie)[0],403)
        cookie["X-DMR-CSRF"] = json.loads(body)["csrf"]
        with patch("dmr_dashboard.sip_account.seal",return_value="test-sealed"):
            code, _, result = self.request("POST",path,data,cookie)
        self.assertEqual(code,200)
        self.assertNotIn(b"test-",result)
        _, _, body = self.request("GET","/api/sip",headers=cookie)
        self.assertNotIn(b"test-",body)
        account = json.loads(body)["account"]
        self.assertEqual(account["accounts"][0]["name"],"Home")
        change = dict(action="enable",id="1",revision=account["revision"])
        self.assertEqual(self.request("POST",path,change,cookie)[0],400)
        change["action"]="delete"
        self.assertEqual(self.request("POST",path,change,cookie)[0],200)

    def test_sip_handset_draft(self):
        path="/api/sip/handsets"
        self.assertEqual(self.request("POST",path,{})[0],401)
        account={"username":"admin","password":"A-long-test-password"}
        self.request("POST","/api/bootstrap",account)
        _,headers,body=self.request("POST","/api/login",account)
        cookie={"Cookie":headers["Set-Cookie"].split(";")[0]}
        self.assertEqual(self.request("POST",path,{},cookie)[0],403)
        cookie["X-DMR-CSRF"]=json.loads(body)["csrf"]
        self.controller.execute(dict(operation="apply",settings=dict(callsign="TEST1",dmr_id=1000999,
                                hotspot_password="test-secret",rf_whitelist_enabled=True,
                                rf_whitelist_ids=[1000001])))
        def view():
            return json.loads(self.request("GET","/api/sip",headers=cookie)[2])
        initial=view()["handsets"]
        self.assertEqual(initial["route"],"direct")
        draft={"members":[1000001,1000999],"revision":initial["revision"]}
        for invalid in ({"members":[True]},{"members":[16000001]},{"members":[1,1]},
                        {"members":[1,2,3]},{"bridge":True},{"host":62033},{"outbound":True}):
            self.assertEqual(self.request("POST",path,{**draft,**invalid},cookie)[0],400)
        self.assertEqual(self.request("POST",path,draft,cookie)[0],200)
        self.assertEqual(self.request("POST",path,draft,cookie)[0],400)
        actual=view()
        self.assertFalse(actual["radio_bridge"] or actual["outbound"])
        listing=actual["handsets"]
        self.assertTrue(listing["shared"])
        self.assertEqual(listing["members"],draft["members"])
        self.assertEqual(listing["blocked"],[1000999])
        self.assertNotIn("test-secret",json.dumps(actual))
        self.assertEqual(self.request("POST",path,dict(members=[],revision=listing["revision"]),cookie)[0],200)
        self.assertFalse(view()["handsets"]["members"])

    def test_sip_private_presets(self):
        self.assertEqual(self.request("GET", "/api/sip")[0], 401)
        path = "/api/sip/preset"
        change = {"id":"16000001", "number":"+61491570006"}
        self.assertEqual(self.request("POST", path, change)[0], 401)
        account = {"username":"admin", "password":"A-long-test-password"}
        self.request("POST","/api/bootstrap",account)
        _, headers, body = self.request("POST","/api/login",account)
        cookie = {"Cookie":headers["Set-Cookie"].split(";")[0]}
        self.assertEqual(self.request("POST", path, change, cookie)[0], 403)
        cookie["X-DMR-CSRF"] = json.loads(body)["csrf"]
        self.assertEqual(self.request("POST", path, change, cookie)[0], 200)
        code, headers, body = self.request("GET", "/api/sip", headers=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn(b"491570006", body)
        self.assertEqual(json.loads(body)["presets"]["16000001"], "0006")
        self.assertFalse(json.loads(body)["outbound"])
        for invalid in ({"id":"16000098"}, {"number":"000"}, {"id":"16000002"},
                        {"number":"0491570006#"}, {"dial":True}):
            self.assertEqual(self.request("POST", path, {**change, **invalid}, cookie)[0], 400)
        code, _, body = self.request("POST", path, {**change, "number":None}, cookie)
        self.assertEqual(code, 200)
        self.assertIsNone(json.loads(body)["presets"]["16000001"])

    def test_direct_admin_navigation_including_recording_playback(self):
        from html.parser import HTMLParser

        class Menu(HTMLParser):
            def __init__(self):
                super().__init__()
                self.nav = False
                self.links = []

            def handle_starttag(self, tag, attrs):
                if tag == 'nav':
                    self.nav = dict(attrs).get('id') == 'admin-nav'
                if self.nav and tag == 'a':
                    self.links.append(dict(attrs))

            def handle_endtag(self, tag):
                if tag == 'nav':
                    self.nav = False

        account = {'username': 'admin', 'password': 'A-long-test-password'}
        self.request('POST', '/api/bootstrap', account)
        _, headers, body = self.request('POST', '/api/login', account)
        cookie = {'Cookie': headers['Set-Cookie'].split(';')[0]}
        pages = ['/settings', '/recordings', '/settings/recording', '/monitor/',
                 '/settings/sip', '/settings/updates', '/settings/remote', '/settings/power']
        for route in pages:
            if route == '/monitor/':
                continue  # Netdata runs in its own tab.
            for suffix in ('', '/?lang=en'):
                status, _, data = self.request('GET', route + suffix, headers=cookie)
                self.assertEqual(status, 200)
                header = data.decode().split('</header>')[0]
                menu = Menu()
                menu.feed(header)
                self.assertEqual([a['href'] for a in menu.links], pages)
                self.assertEqual([a['href'] for a in menu.links if a.get('aria-current') == 'page'], [route])
                self.assertEqual([a['href'] for a in menu.links if a.get('target')], ['/monitor/'])
                self.assertEqual(menu.links[3]['rel'], 'noopener')
                self.assertEqual(menu.links[3]['target'], '_blank')
                self.assertIn('href="/dashboard"', header)
                self.assertEqual(header.count('id="language-select"'), 1)
                self.assertNotIn('<button', header)
        for route in ('/setup', '/setup/', '/dashboard', '/screen'):
            status, _, data = self.request('GET', route, headers=cookie)
            self.assertEqual(status, 200)
            self.assertNotIn(b'id="admin-nav"', data)
        self.assertEqual(self.request('GET', '/settings//')[0], 404)
        self.assertEqual(self.request('GET', '/admin-header.html')[0], 404)

    def test_guest_logout_and_expired_sessions_never_receive_admin_links(self):
        routes = ('/settings', '/recordings', '/settings/recording', '/settings/sip', '/settings/updates', '/settings/remote', '/settings/power')

        def guest_pages(credentials=None):
            for route in routes:
                status, headers, page = self.request('GET', route + '/?lang=en', headers=credentials)
                self.assertEqual(status, 200)
                self.assertEqual(headers['Cache-Control'], 'no-store')
                header = page.split(b'</header>')[0]
                self.assertIn(b'href="/dashboard"', header)
                self.assertIn(b'id="language-select"', header)
                self.assertNotIn(b'id="admin-nav"', page)
                self.assertIn(b'<main class="admin-guest">', page)
                for link in (*routes, '/monitor/'):
                    self.assertNotIn(('href="' + link + '"').encode(), header)

        guest_pages()
        guest_pages({'Cookie': 'dmr_session=invalid'})
        account = {'username': 'admin', 'password': 'A-long-test-password'}
        self.request('POST', '/api/bootstrap', account)
        _, headers, body = self.request('POST', '/api/login', account)
        cookie = {'Cookie': headers['Set-Cookie'].split(';')[0]}
        self.assertIn(b'id="admin-nav"', self.request('GET', '/settings', headers=cookie)[2])
        self.assertEqual(self.request('POST', '/api/logout', {}, headers={
            **cookie, 'X-DMR-CSRF': json.loads(body)['csrf']})[0], 200)
        guest_pages(cookie)
        _, headers, _ = self.request('POST', '/api/login', account)
        fresh = {'Cookie': headers['Set-Cookie'].split(';')[0]}
        now = self.auth.clock()
        self.auth.clock = lambda: now + 1801
        guest_pages(fresh)
        self.assertEqual(self.request('GET', '/admin-nav.html')[0], 404)
        self.assertEqual(self.request('GET', '/admin-session.js')[0], 200)

    def test_power_requires_admin_csrf_and_trusted_origin(self):
        self.assertEqual(self.request('GET','/settings/power')[0],200)
        self.assertEqual(self.request('GET','/power.js')[0],200)
        self.assertEqual(self.request('GET','/api/power')[0],401)
        for action in ('prepare','reboot'):
            self.assertEqual(self.request('POST','/api/power/'+action,{})[0],401)
        account={'username':'admin','password':'A-long-test-password'}
        self.request('POST','/api/bootstrap',account)
        _,headers,body=self.request('POST','/api/login',account)
        cookie={'Cookie':headers['Set-Cookie'].split(';')[0]}
        for action in ('prepare','reboot'):
            self.assertEqual(self.request('POST','/api/power/'+action,{},headers=cookie)[0],403)
        csrf=json.loads(body)['csrf'];headers={**cookie,'X-DMR-CSRF':csrf}
        self.assertEqual(self.request('POST','/api/power/prepare',{},headers=headers)[0],400)
        self.assertEqual(self.request('POST','/api/power/prepare',{},headers={**headers,'Origin':'https://untrusted.example'})[0],403)
        self.assertEqual(self.request('POST','/api/power/recovery',{})[0],400)
        self.assertEqual(self.request('POST','/api/power/recovery',{'receipt':'A'*43})[0],503)
        self.assertEqual(self.request('POST','/api/power/recovery',{'receipt':'A'*43},headers={'Origin':'https://untrusted.example'})[0],403)
        self.assertEqual(self.request('GET','/api/power/recovery')[0],404)

    def test_updates_page_is_separate_and_details_require_admin(self):
        status,_,page=self.request('GET','/settings/updates')
        self.assertEqual(status,200);self.assertIn(b'/updates.js',page)
        self.assertIn(b'/settings?next=updates',page);self.assertNotIn(b'<dialog',page)
        self.assertEqual(self.request('GET','/updates.js')[0],200)
        self.assertEqual(self.request('GET','/updates.css')[0],200)
        self.assertEqual(self.request('GET','/api/updates')[0],401)
        self.assertEqual(self.request('POST','/api/updates/install',{})[0],401)
        self.assertEqual(self.request('POST','/api/updates/fetch',{})[0],401)

    def test_update_upload_and_system_routes_require_administrator_and_csrf(self):
        paths=['/api/updates/upload/'+action for action in ('begin','chunk','finish','cancel')]+['/api/updates/system/'+action for action in ('plan','install','reboot')]
        for path in paths:self.assertEqual(self.request('POST',path,{})[0],401,path)
        account={'username':'admin','password':'A-long-test-password'}
        self.request('POST','/api/bootstrap',account)
        _,headers,body=self.request('POST','/api/login',account)
        cookie={'Cookie':headers['Set-Cookie'].split(';')[0]}
        for path in paths:self.assertEqual(self.request('POST',path,{},headers=cookie)[0],403,path)
        status,_,page=self.request('GET','/settings/updates')
        self.assertIn(b'id="upload-update"',page);self.assertIn(b'id="system-plan"',page);self.assertIn(b'id="device-model"',page)

    def test_updates_submission_requires_cookie_csrf_and_trusted_origin(self):
        from unittest.mock import patch
        account={'username':'admin','password':'A-long-test-password'}
        self.request('POST','/api/bootstrap',account)
        _,headers,body=self.request('POST','/api/login',account)
        credentials={'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':json.loads(body)['csrf']}
        status,_,body=self.request('GET','/api/updates',headers=credentials)
        self.assertEqual(status,200);self.assertFalse(json.loads(body)['can_install'])
        payload={'staged_id':'1'*32}
        self.assertEqual(self.request('POST','/api/updates/install',payload,{'Cookie':credentials['Cookie']})[0],403)
        self.assertEqual(self.request('POST','/api/updates/install',payload,{**credentials,'Origin':'https://evil.invalid'})[0],403)
        original=self.controller.execute
        def execute(message):
            if message.get('operation')=='update_install':
                self.assertEqual(message['settings'],payload)
                return {'ok':True,'accepted':True,'staged_id':'1'*32}
            return original(message)
        with patch.object(self.controller,'execute',side_effect=execute):
            status,_,body=self.request('POST','/api/updates/install',payload,credentials)
        self.assertEqual(status,200);self.assertTrue(json.loads(body)['accepted'])

    def test_download_submission_requires_login_csrf_origin_and_fixed_operation(self):
        from unittest.mock import patch
        account={'username':'admin','password':'A-long-test-password'}
        self.request('POST','/api/bootstrap',account)
        _,headers,body=self.request('POST','/api/login',account)
        credentials={'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':json.loads(body)['csrf']}
        self.assertEqual(self.request('POST','/api/updates/fetch',{}, {'Cookie':credentials['Cookie']})[0],403)
        self.assertEqual(self.request('POST','/api/updates/fetch',{}, {**credentials,'Origin':'https://evil.invalid'})[0],403)
        with patch.object(self.controller,'execute',return_value={'ok':True,'accepted':True}) as execute:
            status,_,body=self.request('POST','/api/updates/fetch',{},credentials)
        self.assertEqual(status,200);self.assertTrue(json.loads(body)['accepted'])
        execute.assert_called_once_with({'operation':'update_fetch','settings':{}})

    def test_settings_is_separate_page_and_master_directory_requires_login(self):
        for path in ('/settings','/setup'):
            status,_,body=self.request('GET',path)
            self.assertEqual(status,200)
            self.assertIn(b'/settings.js',body)
            self.assertNotIn(b'<dialog',body)
        status,_,body=self.request('GET','/dashboard')
        self.assertIn(b'href="/settings"',body)
        self.assertNotIn(b'<dialog',body)
        self.assertEqual(self.request('GET','/api/masters')[0],401)

    def test_wifi_contacts_and_flags_have_expected_access(self):
        for path in ('/api/wifi','/api/contacts'):
            self.assertEqual(self.request('GET',path)[0],401)
        for path in ('/api/wifi','/api/wifi/scan','/api/wifi/enable','/api/contacts/update'):
            self.assertEqual(self.request('POST',path,{})[0],401)
        self.assertEqual(self.request('GET','/flags/us.svg')[0],200)
        self.assertEqual(self.request('GET','/flags/../../etc/passwd')[0],404)
        self.assertEqual(json.loads(self.request('GET','/country-codes.json')[2])['china'],'cn')

    def test_bootstrap_login_cookie_csrf_and_logout(self):
        account = {"username": "admin", "password": "A-long-test-password"}
        self.assertEqual(self.request("POST", "/api/bootstrap", account)[0], 200)
        status, headers, body = self.request("POST", "/api/login", account)
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        csrf = json.loads(body)["csrf"]
        cookie_header = {"Cookie": cookie.split(";")[0]}
        self.assertEqual(self.request("POST", "/api/logout", {}, cookie_header)[0], 403)
        cookie_header["X-DMR-CSRF"] = csrf
        self.assertEqual(self.request("POST", "/api/logout", {}, cookie_header)[0], 200)
        self.assertFalse(json.loads(self.request("GET", "/api/session", headers=cookie_header)[2])["authenticated"])
    def test_authenticated_settings_persist_without_exposing_secret(self):
        account={"username":"admin","password":"A-long-test-password"}
        self.request("POST","/api/bootstrap",account)
        _,headers,body=self.request("POST","/api/login",account)
        credentials={"Cookie":headers["Set-Cookie"].split(";")[0], "X-DMR-CSRF":json.loads(body)["csrf"]}
        self.assertFalse(json.loads(self.request("GET","/api/settings",headers=credentials)[2])["configured"])
        config={"callsign":"TEST1","dmr_id":1000001,"rx_frequency":145000000,"tx_frequency":145600000,"hotspot_password":"private-test-secret"}
        self.assertEqual(self.request("POST","/api/settings",config,{"Cookie":credentials["Cookie"]})[0],403)
        self.assertEqual(self.request("POST","/api/settings",{"rf_whitelist_enabled":True,"rf_whitelist_ids":[]},credentials)[0],400)
        status,_,body=self.request("POST","/api/settings",config,credentials)
        self.assertEqual(status,200)
        self.assertNotIn(b"private-test-secret",body)
        status,_,body=self.request("GET","/api/settings",headers=credentials)
        self.assertEqual(status,200)
        self.assertTrue(json.loads(body)["settings"]["hotspot_password_set"])
        self.assertTrue(json.loads(body)["configured"])
        self.assertNotIn(b"private-test-secret",self.request("GET","/api/state")[2])
        status,_,body=self.request("POST","/api/wifi",{"ssid":"TEST-NET","password":"wifi-fixture-only"},credentials)
        self.assertEqual(status,200)
        self.assertNotIn(b"wifi-fixture-only",body)
        self.assertEqual(self.request("POST","/api/contacts/update",{},credentials)[0],200)
        self.assertEqual(self.request("POST","/api/wifi/enable",{"country":"AU"},credentials)[0],200)
        self.assertEqual(self.request("POST","/api/wifi/enable",{"country":"ZZ"},credentials)[0],400)

    def test_public_pages_expose_only_the_default_language(self):
        self.controller.execute({"operation":"apply","settings":{"callsign":"TEST1","dmr_id":1000001,"hotspot_password":"private-language-test-secret","ui_language":"en","rf_whitelist_enabled":True,"rf_whitelist_ids":[1000001]}})
        for path in ("/dashboard","/screen","/settings","/setup","/settings/updates","/settings/power","/settings/power/"):
            status,_,body=self.request("GET",path)
            self.assertEqual(status,200)
            self.assertIn(b'lang="en" data-default-language="en"',body)
            self.assertIn(b'/i18n.js',body)
            self.assertNotIn(b'private-language-test-secret',body)
            self.assertNotIn(b'1000001',body)
        self.assertEqual(self.request("GET","/i18n.js")[0],200)
        self.assertEqual(self.request("GET","/api/settings")[0],401)

    def test_cross_origin_and_dns_rebinding_rejected(self):
        account = {"username": "admin", "password": "A-long-test-password"}
        self.assertEqual(self.request("POST", "/api/bootstrap", account, {"Origin": "https://evil.invalid"})[0], 403)
        self.assertEqual(self.request("POST", "/api/bootstrap", account, {"Host": "attacker.invalid"})[0], 403)
        self.assertTrue(self.auth.needs_setup())

    def test_privacy_requires_login_csrf_and_never_returns_key(self):
        from dmr_dashboard.privacy import PrivacyManager
        from test_privacy import Service, KEY
        self.assertEqual(self.request('GET','/api/privacy')[0],401)
        self.assertEqual(self.request('POST','/api/privacy',{})[0],401)
        account={'username':'admin','password':'A-long-test-password'}
        self.request('POST','/api/bootstrap',account)
        _,headers,body=self.request('POST','/api/login',account)
        credentials={'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':json.loads(body)['csrf']}
        self.controller._privacy_manager=PrivacyManager(self.controller.root,dry_run=True,runner=Service())
        self.assertEqual(self.request('POST','/api/settings',{'callsign':'TEST1','dmr_id':1000001},credentials)[0],200)
        payload={'enabled':True,'key_id':1,'key_hex':KEY}
        self.assertEqual(self.request('POST','/api/privacy',payload,{'Cookie':credentials['Cookie']})[0],403)
        self.assertEqual(self.request('POST','/api/privacy',payload,{**credentials,'Origin':'https://evil.invalid'})[0],403)
        code,_,body=self.request('POST','/api/privacy',payload,credentials)
        self.assertEqual(code,200,body);self.assertNotIn(KEY.encode(),body)
        for path in ('/api/privacy','/api/settings','/api/state','/settings','/settings.js'):
            code,_,body=self.request('GET',path,headers=credentials)
            self.assertEqual(code,200);self.assertNotIn(KEY.encode(),body)
        code,_,body=self.request('POST','/api/privacy',{**payload,'unknown':KEY},credentials)
        self.assertEqual(code,400);self.assertNotIn(KEY.encode(),body)
        self.assertEqual(self.request('POST','/api/privacy',{'enabled':False,'key_id':1,'key_hex':'','delete_key':True},credentials)[0],200)
        self.assertFalse((self.controller.root/'RFPrivacy.key').exists())

    def test_recovery_only_proved_invalid_receipt_is_terminal(self):
        from unittest.mock import patch
        for response,expected in [
            ({'ok':False,'error':'temporarily unavailable'},503),
            ({'ok':False,'invalid_receipt':True,'error':'invalid receipt'},400),
            ({'ok':True,'phase':'starting','services_restored':False},200)]:
            with patch.object(self.controller,'execute',return_value=response):
                self.assertEqual(self.request('POST','/api/power/recovery',{'receipt':'A'*43})[0],expected)


if __name__ == "__main__":
    unittest.main()
