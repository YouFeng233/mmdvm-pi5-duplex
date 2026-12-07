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

    def test_gateway_owns_complete_station_info(self):
        import configparser
        settings=validate({**VALID,'color_code':12,'slot2':False})
        parser=configparser.ConfigParser(strict=False)
        parser.read_string(render(settings)['Gateway.ini'])
        self.assertEqual(parser['Info']['Callsign'],'TEST1')
        self.assertEqual(parser['Info'].getint('RXFrequency'),434755000)
        self.assertEqual(parser['Info'].getint('TXFrequency'),439755000)
        self.assertEqual(parser['Info'].getint('ColorCode'),12)
        self.assertEqual(parser['Info'].getint('Duplex'),1)
        self.assertEqual(parser['Info'].getint('Slot2'),0)

    def test_essid_none_uses_base_id_and_extension_is_per_network(self):
        ini=render(validate(VALID))['Gateway.ini']
        self.assertIn('[General]\nId=1000001\n',ini)
        self.assertIn('[DMR Network 1]\nId=1000001\n',ini)
        self.assertNotIn('Id=100000100',ini)
        ini=render(validate({**VALID,'essid':3}))['Gateway.ini']
        self.assertIn('[General]\nId=1000001\n',ini)
        self.assertIn('[DMR Network 1]\nId=100000103\n',ini)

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
            self.assertIn('Password="test-secret"',(Path(directory)/"Gateway.ini").read_text())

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

class RFWhitelistTests(unittest.TestCase):
    def test_off_keeps_list_but_emits_no_filter(self):
        settings=validate({**VALID,"rf_whitelist_ids":[1000002,1000001]})
        self.assertFalse(settings["rf_whitelist_enabled"])
        self.assertEqual(settings["rf_whitelist_ids"],[1000001,1000002])
        self.assertNotIn("WhiteList=",render(settings)["Host.ini"])
        self.assertEqual(render(settings)["Gateway.ini"],render(validate(VALID))["Gateway.ini"])

    def test_enabled_list_is_normalized_and_chunked_for_native_reader(self):
        ids=list(range(1000001,1000501))
        settings=validate({**VALID,"rf_whitelist_enabled":True,"rf_whitelist_ids":ids[::-1]})
        lines=[line for line in render(settings)["Host.ini"].splitlines() if line.startswith("WhiteList=")]
        self.assertEqual([int(i) for line in lines for i in line.split("=",1)[1].split(",")],ids)
        self.assertTrue(all(len(line)<400 for line in lines))
        self.assertEqual(validate({**VALID,"rf_whitelist_ids":[1000001,1000001]})["rf_whitelist_ids"],[1000001])

    def test_invalid_or_empty_enabled_list_rejected_without_config_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            c=Controller(Path(directory),dry_run=True);c.execute({"operation":"apply","settings":VALID})
            before={p.name:p.read_bytes() for p in Path(directory).iterdir()}
            cases=[{"rf_whitelist_enabled":True},{"rf_whitelist_enabled":1},{"rf_whitelist_ids":"1000001"},{"rf_whitelist_ids":[True]},{"rf_whitelist_ids":[0]},{"rf_whitelist_ids":[16777216]},{"rf_whitelist_ids":["1000001\nEnable=0"]},{"rf_whitelist_ids":[1000001]*501}]
            for data in cases:
                with self.subTest(data=data),self.assertRaises(ValueError):c.execute({"operation":"apply","settings":data})
                self.assertEqual({p.name:p.read_bytes() for p in Path(directory).iterdir()},before)

    def test_switch_off_retains_ids_and_existing_password(self):
        with tempfile.TemporaryDirectory() as directory:
            c=Controller(Path(directory),dry_run=True)
            c.execute({"operation":"apply","settings":{**VALID,"rf_whitelist_enabled":True,"rf_whitelist_ids":[1000001]}})
            result=c.execute({"operation":"apply","settings":{"rf_whitelist_enabled":False}})
            self.assertEqual(result["settings"]["rf_whitelist_ids"],[1000001])
            self.assertTrue(result["settings"]["hotspot_password_set"])
            self.assertNotIn("WhiteList=",(Path(directory)/"Host.ini").read_text())

class LanguageSettingsTests(unittest.TestCase):
    def test_language_only_save_does_not_restart_radio_or_oled(self):
        with tempfile.TemporaryDirectory() as directory:
            c=Controller(Path(directory),dry_run=True);c.execute({"operation":"apply","settings":VALID})
            before={name:(Path(directory)/name).read_bytes() for name in ("Host.ini","Gateway.ini","OLED.json")}
            result=c.execute({"operation":"apply","settings":{"ui_language":"en"}})
            self.assertFalse(result["radio_restarted"])
            self.assertFalse(result["oled_restarted"])
            self.assertFalse(result["fan_applied"])
            self.assertEqual(c.load()["ui_language"],"en")
            self.assertEqual(c.execute({"operation":"public_preferences"}),{"ok":True,"ui_language":"en"})
            self.assertEqual({name:(Path(directory)/name).read_bytes() for name in before},before)

    def test_unknown_language_is_rejected(self):
        for language in ("fr","<script>",True,None,[],{}):
            with self.subTest(language=language),self.assertRaises(ValueError):validate({**VALID,"ui_language":language})
