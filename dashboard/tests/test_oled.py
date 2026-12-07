import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from dmr_dashboard.settings import DEFAULTS, OLED_MODELS, validate, oled_config
from dmr_dashboard.control import Controller

VALID={'callsign':'TEST1','dmr_id':1000001,'rx_frequency':434755000,'tx_frequency':439755000,'hotspot_password':'never-on-oled'}

class OLEDTests(unittest.TestCase):
    def test_validation_migration_and_no_secret(self):
        s=validate(VALID)
        self.assertEqual(s['oled_model'],'off')
        self.assertNotIn('never-on-oled',json.dumps(oled_config(s)))
        for change in ({'oled_model':[]},{'oled_model':'unknown'},{'oled_bus':True},{'oled_address':'0x40'},{'oled_rotation':90},{'oled_brightness':101},{'oled_test':1}):
            with self.subTest(change=change),self.assertRaises(ValueError):validate({**VALID,**change})
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'settings.json').write_text(json.dumps(VALID))
            self.assertEqual(Controller(root,dry_run=True).load()['oled_model'],'off')

    def test_oled_only_save_does_not_restart_radio(self):
        with tempfile.TemporaryDirectory() as directory:
            controller=Controller(Path(directory),dry_run=True)
            controller.execute({'operation':'apply','settings':VALID})
            before=(Path(directory)/'Gateway.ini').read_bytes()
            result=controller.execute({'operation':'apply','settings':{'oled_model':'sh1106_128x64','oled_test':True}})
            self.assertFalse(result['radio_restarted'])
            self.assertTrue(result['oled_restarted'])
            self.assertEqual(before,(Path(directory)/'Gateway.ini').read_bytes())
            self.assertNotIn('never-on-oled',(Path(directory)/'OLED.json').read_text())

    def test_off_never_opens_i2c_and_missing_device_isolated(self):
        from dmr_dashboard.oled import run
        class Stop:
            stopped=False
            def is_set(self):return self.stopped
            def wait(self,_):self.stopped=True
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);config=root/'config.json';status=root/'status.json'
            config.write_text(json.dumps(oled_config(validate(VALID))))
            with patch('dmr_dashboard.oled.open_device') as factory:
                run(Stop(),config,status,device_factory=factory)
                factory.assert_not_called()
            self.assertEqual(json.loads(status.read_text(encoding="utf-8"))['state'],'disabled')
            config.write_text(json.dumps(oled_config(validate({**VALID,'oled_model':'ssd1306_128x64'}))))
            def absent(_):raise OSError('I2C device absent')
            run(Stop(),config,status,device_factory=absent)
            self.assertEqual(json.loads(status.read_text(encoding="utf-8"))['state'],'error')

    def test_real_drivers_render_all_models_and_rotations(self):
        try:import luma.oled
        except ImportError:self.skipTest('Linux image package python3-luma.oled required')
        from dmr_dashboard.oled import open_device,frame
        class Serial:
            def __init__(self):self.commands=[];self.payloads=[]
            def command(self,*values):self.commands.append(values)
            def data(self,values):self.payloads.append(bytes(values))
            def cleanup(self):pass
        for model in (name for name in OLED_MODELS if name!='off'):
            for rotation in (0,180):
                with self.subTest(model=model,rotation=rotation):
                    config=oled_config(validate({**VALID,'oled_model':model,'oled_rotation':rotation,'oled_test':True}))
                    serial=Serial();device=open_device(config,serial)
                    image=frame({},config,(device.width,device.height));device.display(image.convert(device.mode))
                    self.assertTrue(serial.commands)
                    self.assertGreater(sum(map(len,serial.payloads)),0)
                    self.assertIsNotNone(image.getbbox())
                    device.cleanup()

    def test_square_screen_uses_both_slot_regions(self):
        from dmr_dashboard.oled import frame
        config=oled_config(validate({**VALID,'oled_model':'sh1107_128x128'}))
        state={'broker':True,'slots':{'2':{'target':91,'group':True,'callsign':'TEST2','dmr_id':1000002,'status':'active'}}}
        image=frame(state,config,(128,128))
        self.assertEqual(image.size,(128,128))
        self.assertIsNotNone(image.crop((0,100,128,128)).getbbox())
