import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard.settings import validate, render, public_settings
from dmr_dashboard.control import Controller

VALID = {"callsign":"TEST1", "dmr_id":1000001, "rx_frequency":434755000,
         "tx_frequency":439755000, "color_code":12, "hotspot_password":"test-secret"}

class SettingsTests(unittest.TestCase):
    def test_dmr_fields_and_both_bands(self):
        settings = validate(VALID)
        ini = render(settings)
        self.assertIn("ColorCode=12", ini["Host.ini"])
        self.assertIn("Slot1=1\nSlot2=1", ini["Host.ini"])
        self.assertIn("Duplex=1", ini["Host.ini"])
        self.assertIn("Enabled=0", ini["Gateway.ini"])
        self.assertNotIn("test-secret", json.dumps(public_settings(settings)))
        self.assertEqual(validate({**VALID,"rx_frequency":145000000,"tx_frequency":145600000})["bandwidth"],12500)
        for bad in ({"color_code":16},{"slot1":False,"slot2":False},{"bandwidth":25000},
                    {"rx_frequency":200000000},{"uart_port":"/etc/passwd"},
                    {"hotspot_password":"x\nEnabled=1"},{"timezone":"../etc/passwd"},
                    {"arbitrary":"command"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate({**VALID, **bad})

    def test_apply_keeps_password_and_rejects_invalid_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            controller=Controller(Path(directory),dry_run=True)
            controller.execute({"operation":"apply","settings":VALID})
            result=controller.execute({"operation":"apply","settings":{"timezone":"Asia/Shanghai","slot2":False}})
            self.assertTrue(result["ok"])
            self.assertTrue(result["settings"]["hotspot_password_set"])
            self.assertNotIn("hotspot_password",result["settings"])
            before=(Path(directory)/"Host.ini").read_bytes()
            with self.assertRaises(ValueError):
                controller.execute({"operation":"apply","settings":{"color_code":99}})
            self.assertEqual((Path(directory)/"Host.ini").read_bytes(),before)
            self.assertIn("Password=test-secret",(Path(directory)/"Gateway.ini").read_text())

    def test_partial_write_failure_restores_every_previous_file(self):
        import dmr_dashboard.control as control
        with tempfile.TemporaryDirectory() as directory:
            controller=Controller(Path(directory),dry_run=True)
            controller.execute({"operation":"apply","settings":VALID})
            before={p.name:p.read_bytes() for p in Path(directory).iterdir()}
            original=control.write_atomic
            writes=0
            def fail_once(*args,**kwargs):
                nonlocal writes
                writes+=1
                if writes==2:
                    raise OSError("simulated write failure")
                return original(*args,**kwargs)
            with patch.object(control,"write_atomic",side_effect=fail_once):
                with self.assertRaises(ValueError):
                    controller.execute({"operation":"apply","settings":{"color_code":3}})
            self.assertEqual({p.name:p.read_bytes() for p in Path(directory).iterdir()},before)
