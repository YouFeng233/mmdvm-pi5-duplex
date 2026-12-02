import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from dmr_dashboard.auth import Auth
from dmr_dashboard.state import State
from dmr_dashboard.server import handler

class OriginTests(unittest.TestCase):
    def test_two_https_origins_coexist_and_both_require_tls_proxy_header(self):
        with tempfile.TemporaryDirectory() as directory:
            state=State(Path(directory)/"calls.sqlite")
            auth=Auth(Path(directory)/"auth.sqlite")
            account={"username":"admin","password":"A-long-test-password"}
            auth.bootstrap(account["username"],account["password"])
            origins=["https://pi.example.ts.net","https://dmr.example.net"]
            server=ThreadingHTTPServer(("127.0.0.1",0),handler(state,auth,public_origin=origins))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for origin,proto,status in ((origins[0],"https",200),(origins[1],"https",200),
                    ("https://attacker.invalid","https",403),(origins[0],"http",403)):
                    connection=http.client.HTTPConnection("127.0.0.1",server.server_port)
                    connection.request("POST","/api/login",json.dumps(account),{"Content-Type":"application/json","Origin":origin,"X-Forwarded-Proto":proto})
                    response=connection.getresponse()
                    self.assertEqual(response.status,status)
                    if status==200:
                        self.assertIn("Secure",response.getheader("Set-Cookie"))
                    response.read();connection.close()
            finally:
                server.shutdown();server.server_close();thread.join();auth.db.close();state.close()
