import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aV1sAAAAASUVORK5CYII=')
class GuiCollectorTests(unittest.TestCase):
    def collect(self,root,record):
        serial=root/'serial.log'
        serial.write_text('DMR_GUI_PNG=screen:0:'+base64.b64encode(PNG).decode()+'\nDMR_GUI_SELFTEST='+json.dumps(record)+'\nreboot: Power down\n')
        script=Path(__file__).resolve().parents[1]/'scripts/collect-gui-test.py'
        result=subprocess.run([sys.executable,'-B',str(script),str(serial),str(root/'output'),'--qemu-exit','0'],capture_output=True,text=True,timeout=10)
        return result,json.loads((root/'output/gui-cold-boot-verification.json').read_text())
    def test_valid_png_transport_is_verified_and_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            result,record=self.collect(root,{'checks':{'example':True},'details':{'screen':{'bytes':len(PNG),'sha256':hashlib.sha256(PNG).hexdigest()}},'passed':True})
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue(record['shutdown_verified'])
            self.assertEqual((root/'output/preview-5-screen.png').read_bytes(),PNG)
    def test_missing_final_image_metadata_still_writes_failed_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            result,record=self.collect(root,{'checks':{'recovery':False},'details':{},'passed':False})
            self.assertEqual(result.returncode,1,result.stderr)
            self.assertFalse(record['passed']);self.assertFalse(record['checks']['image_evidence_complete'])
            self.assertIn('collection_errors',record['details'])
            self.assertFalse((root/'output/preview-5-screen.png').exists())
