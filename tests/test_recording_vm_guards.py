"""A rejected VM fixture must never run diagnostics, writes or power actions."""
from pathlib import Path
import runpy
import subprocess
import unittest
from unittest.mock import patch

class VMGuestGuardTests(unittest.TestCase):
    def reject(self,name):
        path=Path(__file__).parent.parent/'scripts/test-fixtures'/name
        with (patch.object(subprocess,'run',side_effect=AssertionError('No guest commands allowed')),
              patch.object(Path,'write_text',side_effect=AssertionError('No guest writes allowed'))):
            with self.assertRaises(SystemExit) as rejected:runpy.run_path(str(path),run_name='__main__')
        self.assertIn('explicitly marked disposable',str(rejected.exception))
    def test_kernel_prerequisite_rejects_before_guest_cleanup(self):
        self.reject('recording-nfs-kernel-probe.py')
    def test_queue_reboot_rejects_before_helpers_or_guest_cleanup(self):
        self.reject('recording-nfs-reboot-guest.py')
