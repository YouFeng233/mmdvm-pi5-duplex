import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

class LanguageBuildTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        scripts=self.root/'scripts';scripts.mkdir()
        source=Path(__file__).parent.parent/'scripts/build-i18n.py'
        self.script=scripts/source.name;shutil.copyfile(source,self.script)
        self.static=self.root/'dashboard/dmr_dashboard/static';self.static.mkdir(parents=True)
        (self.static/'i18n-en.json').write_text(json.dumps({'词条':'Entry','旧词条':'Legacy entry'}))
        self.js=self.static/'i18n.js'
    def tearDown(self):self.temp.cleanup()
    def run_builder(self,*args):
        return subprocess.run([sys.executable,'-B',str(self.script),*args],capture_output=True,text=True)
    def test_canonical_build_and_check(self):
        self.js.write_text('const wrapper=1;\n const english = {};\n const allowed = ["en"];\n')
        self.assertEqual(self.run_builder().returncode,0)
        self.assertEqual(self.run_builder('--check').returncode,0)
        self.assertIn('Legacy entry',self.js.read_text())
    def test_inline_additions_are_not_silently_discarded(self):
        self.js.write_text(' const english = {};\n Object.assign(english,{"旧词条":"Legacy entry"});\n const allowed = ["en"];\n')
        before=self.js.read_bytes()
        result=self.run_builder()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('refusing to discard',result.stdout+result.stderr)
        self.assertEqual(self.js.read_bytes(),before)
