import tempfile
from pathlib import Path
import unittest

from dmr_dashboard.control import Controller
from dmr_dashboard.settings import render, validate
from dmr_dashboard.sip_route import MARKER


class RouteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ctrl = Controller(self.root,dry_run=True)
        self.settings = dict(callsign="TEST1",dmr_id=1000999,rx_frequency=434755000,
                             tx_frequency=439755000,color_code=12,hotspot_password="test-secret")
        self.marker = self.root/"sip-route-v1"

    def save(self, settings):
        self.ctrl.execute({"operation":"apply","settings":settings})
        return (self.root/"Host.ini").read_text()

    def test_default_then_protected_resave(self):
        original = self.save(self.settings)
        self.assertIn("LocalPort=62032\nGatewayAddress=127.0.0.1\nGatewayPort=62031",original)
        gateway = (self.root/"Gateway.ini").read_bytes()
        self.marker.write_bytes(MARKER)
        protected = self.save({})
        self.assertEqual((self.root/"Gateway.ini").read_bytes(),gateway)
        self.assertIn("LocalPort=62034\nGatewayAddress=127.0.0.1\nGatewayPort=62032",protected)
        self.assertEqual(self.save({"color_code":3}),protected.replace("ColorCode=12","ColorCode=3"))
        self.assertIn(b"RptPort=62032",gateway)
        self.assertIn(b"LocalPort=62031",gateway)
        self.marker.unlink()
        with self.assertRaises(ValueError):
            self.save({})
        self.assertNotIn("GatewayPort=62031",(self.root/"Host.ini").read_text())

    def test_invalid_and_untrusted_settings(self):
        self.marker.write_bytes(b"0")
        with self.assertRaises(ValueError):
            self.save(self.settings)
        self.assertFalse((self.root/"Host.ini").exists())
        with self.assertRaises(ValueError):
            validate({**self.settings,"sip_route":True})
        with self.assertRaises(ValueError):
            render(self.settings,sip_route="on")


if __name__ == "__main__":
    unittest.main()
