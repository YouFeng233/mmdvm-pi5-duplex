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

    def test_handset_file_and_mismatched_paths(self):
        from dmr_dashboard.sip_panel import handsets
        self.save(self.settings)
        self.assertEqual(handsets(self.ctrl)["route"],"direct")
        self.marker.write_bytes(MARKER)
        self.assertEqual(handsets(self.ctrl)["route"],"mismatch")
        host=self.save({})
        saved=handsets(self.ctrl,dict(members=[1000999],revision=handsets(self.ctrl)["revision"]))
        self.assertEqual(saved["route"],"paired")
        self.assertEqual((self.root/"sip-handsets-v1.json").stat().st_mode & 0o777,0o600)
        for bad in ("GatewayPort=62031","GatewayPort=62032\nGatewayPort=62031"):
            (self.root/"Host.ini").write_text(host.replace("GatewayPort=62032",bad))
            self.assertEqual(handsets(self.ctrl)["route"],"mismatch")
        self.save(dict(dmr_id=1000998))
        self.assertEqual(handsets(self.ctrl)["error"],"station")
        with self.assertRaises(ValueError):
            handsets(self.ctrl,dict(members=[],revision=saved["revision"]))
        (self.root/"sip-handsets-v1.json").write_text("{")
        self.assertEqual(handsets(self.ctrl)["error"],"invalid")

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
