import importlib.util
from pathlib import Path
import tempfile
import os
import unittest

spec=importlib.util.spec_from_file_location('image_paths',Path(__file__).resolve().parents[1]/'scripts/image_paths.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

@unittest.skipUnless(os.name=='posix','Linux image symlink semantics')
class ImagePathTests(unittest.TestCase):
    def test_legacy_and_managed_core_resolve_inside_mounted_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);legacy=root/'usr/local/bin/MMDVM-Host';legacy.parent.mkdir(parents=True);legacy.write_bytes(b'OLD')
            self.assertEqual(module.core_path(root,'MMDVM-Host').read_bytes(),b'OLD')
            native=root/'opt/dmr-dashboard/dmr_dashboard/native/MMDVM-Host';native.parent.mkdir(parents=True);native.write_bytes(b'NEW');legacy.unlink();legacy.symlink_to('/opt/dmr-dashboard/dmr_dashboard/native/MMDVM-Host')
            self.assertEqual(module.core_path(root,'MMDVM-Host').read_bytes(),b'NEW')
            legacy.unlink();legacy.symlink_to('/etc/shadow')
            with self.assertRaises(ValueError):module.core_path(root,'MMDVM-Host')
            with self.assertRaises(ValueError):module.core_path(root,'../../etc/shadow')
