from pathlib import Path
import tempfile
import unittest
from dmr_dashboard.fan import apply,PROFILES
from dmr_dashboard.settings import validate
from dmr_dashboard.control import Controller

VALID={'callsign':'TEST1','dmr_id':1000001,'hotspot_password':'fixture-only'}
class FanTests(unittest.TestCase):
    def test_profiles_touch_only_active_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            zone=Path(directory)
            for i in range(5):
                (zone/('trip_point_'+str(i)+'_temp')).write_text('110000' if i==0 else '50000')
                (zone/('trip_point_'+str(i)+'_type')).write_text('critical' if i==0 else 'active')
            for name,values in PROFILES.items():
                apply(name,zone)
                self.assertEqual([int((zone/('trip_point_'+str(i)+'_temp')).read_text()) for i in range(1,5)],list(values))
                self.assertEqual((zone/'trip_point_0_temp').read_text(),'110000')
            (zone/'trip_point_1_type').write_text('critical')
            with self.assertRaises(ValueError):apply('cool',zone)
        with self.assertRaises(ValueError):validate({**VALID,'fan_profile':[]})

    def test_missing_fan_hardware_does_not_block_service_startup(self):
        from dmr_dashboard.fan import main
        from unittest.mock import patch
        import json
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with patch('builtins.print') as output:
                main(root/'not-configured.json',root/'no-thermal-zone')
            result=json.loads(output.call_args.args[0])
            self.assertEqual(result['state'],'unavailable')
            self.assertEqual(result['profile'],'cool')
            self.assertEqual(list(root.iterdir()),[])

    def test_fan_only_save_keeps_radio_and_oled_running(self):
        with tempfile.TemporaryDirectory() as directory:
            controller=Controller(Path(directory),dry_run=True)
            controller.execute({'operation':'apply','settings':VALID})
            result=controller.execute({'operation':'apply','settings':{'fan_profile':'performance'}})
            self.assertTrue(result['fan_applied']);self.assertFalse(result['radio_restarted']);self.assertFalse(result['oled_restarted'])
