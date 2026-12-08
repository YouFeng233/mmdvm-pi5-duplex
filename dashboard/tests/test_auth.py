import tempfile
import unittest
from pathlib import Path
from dmr_dashboard.auth import Auth, AuthError

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.now = 1000
        self.auth = Auth(Path(self.temp.name) / "auth.sqlite", clock=lambda: self.now)
    def tearDown(self):
        self.auth.db.close()
        self.temp.cleanup()
    def test_no_default_account_and_password_is_not_stored(self):
        self.assertTrue(self.auth.needs_setup())
        self.auth.bootstrap("admin", "A-long-test-password")
        row = self.auth.db.execute("SELECT password FROM users").fetchone()
        self.assertNotIn("A-long-test-password", row)
        with self.assertRaises(AuthError):
            self.auth.bootstrap("other", "A-long-test-password")
    def test_login_csrf_expiry_logout(self):
        self.auth.bootstrap("admin", "A-long-test-password")
        token, csrf = self.auth.login("admin", "A-long-test-password", "127.0.0.1")
        self.assertEqual(self.auth.session(token)["csrf"], csrf)
        self.auth.logout(token)
        self.assertIsNone(self.auth.session(token))
        token, _ = self.auth.login("admin", "A-long-test-password", "127.0.0.1")
        self.now += 1801
        self.assertIsNone(self.auth.session(token))
    def test_service_restart_keeps_account_but_requires_fresh_login(self):
        self.auth.bootstrap('admin','A-long-test-password')
        token,csrf=self.auth.login('admin','A-long-test-password','127.0.0.1')
        self.auth.db.close()
        self.auth=Auth(Path(self.temp.name)/'auth.sqlite',clock=lambda:self.now)
        self.assertFalse(self.auth.needs_setup())
        self.assertIsNone(self.auth.session(token))
        replacement,unused=self.auth.login('admin','A-long-test-password','127.0.0.1')
        self.assertIsNotNone(self.auth.session(replacement))

    def test_login_is_rate_limited(self):
        self.auth.bootstrap("admin", "A-long-test-password")
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.login("admin", "wrong-password", "peer")
        with self.assertRaisesRegex(AuthError, "五分钟"):
            self.auth.login("admin", "A-long-test-password", "peer")
        self.now += 301
        self.assertTrue(self.auth.login("admin", "A-long-test-password", "peer")[0])

if __name__ == "__main__":
    unittest.main()
