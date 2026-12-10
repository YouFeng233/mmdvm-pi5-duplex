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
    def test_runtime_refresh_rejects_live_root_before_any_writes(self):
        import importlib.util
        path=Path(__file__).parent.parent/'scripts/test-fixtures/refresh-recording-runtime.py'
        spec=importlib.util.spec_from_file_location('rejected_recording_runtime_fixture',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with patch.object(Path,'write_text',side_effect=AssertionError('No writes')):
            with self.assertRaises(ValueError):module.refresh(Path('/'))
    def test_kernel_prerequisite_rejects_before_guest_cleanup(self):
        self.reject('recording-nfs-kernel-probe.py')
    def test_queue_reboot_rejects_before_helpers_or_guest_cleanup(self):
        self.reject('recording-nfs-reboot-guest.py')
    def test_maintenance_rejects_before_helpers_or_poweroff(self):
        self.reject('recording-maintenance-guest.py')
    def test_maintenance_runner_rejects_before_qemu_or_writes(self):
        self.reject('recording-maintenance-runner.py')

    def test_runtime_migration_guest_rejects_before_diagnostics_or_poweroff(self):
        self.reject('runtime-migration-guest.py')
    def test_runtime_migration_runner_rejects_before_image_creation(self):
        self.reject('runtime-migration-runner.py')
    def test_runtime_migration_preparer_refuses_live_root(self):
        import importlib.util
        path=Path(__file__).parent.parent/'scripts/test-fixtures/prepare-runtime-migration-root.py'
        spec=importlib.util.spec_from_file_location('rejected_runtime_prepare',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with patch.object(Path,'write_text',side_effect=AssertionError('No writes')):
            with self.assertRaises(ValueError):module.prepare(Path('/'))

    def test_runtime_recovery_guest_rejects_before_any_power_action(self):
        self.reject('runtime-recovery-guest.py')
    def test_runtime_recovery_runner_rejects_before_image_creation(self):
        self.reject('runtime-recovery-runner.py')
    def test_runtime_recovery_preparer_refuses_live_root(self):
        import importlib.util
        path=Path(__file__).parent.parent/'scripts/test-fixtures/prepare-runtime-recovery-root.py'
        spec=importlib.util.spec_from_file_location('rejected_recovery_prepare',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with patch.object(Path,'write_text',side_effect=AssertionError('No writes')):
            with self.assertRaises(ValueError):module.prepare(Path('/'),Path('/'))

    def test_runtime_continuation_rejects_before_power_action(self):
        self.reject('runtime-continuation-guest.py')

    def test_production_guest_rejects_before_unit_override_or_poweroff(self):
        self.reject('runtime-production-guest.py')
    def test_production_runner_rejects_before_image_creation(self):
        self.reject('runtime-production-runner.py')

    def test_system_apt_repo_builder_refuses_before_keys_packages_or_output(self):
        self.reject('build-system-recording-repo.py')

    def test_system_recording_guest_rejects_before_power_action(self):
        self.reject('system-recording-guest.py')
    def test_system_recording_worker_rejects_before_apt(self):
        self.reject('system-recording-worker.py')
    def test_system_recording_runner_rejects_before_image_creation(self):
        self.reject('system-recording-runner.py')
    def test_system_recording_preparer_refuses_live_root(self):
        import importlib.util
        path=Path(__file__).parent.parent/'scripts/test-fixtures/prepare-system-recording-root.py'
        spec=importlib.util.spec_from_file_location('rejected_system_recording_prepare',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with patch.object(Path,'write_text',side_effect=AssertionError('No writes')):
            with self.assertRaises(ValueError):module.prepare(Path('/'))
    def test_system_recording_revision_refuses_live_root(self):
        import importlib.util
        path=Path(__file__).parent.parent/'scripts/test-fixtures/revise-system-recording-root.py'
        spec=importlib.util.spec_from_file_location('rejected_system_recording_revision',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with patch.object(Path,'write_text',side_effect=AssertionError('No writes')):
            with self.assertRaises(ValueError):module.revise(Path('/'))
    def test_launcher_guest_refuses_before_poweroff(self):
        self.reject('launcher-migration-guest.py')
    def test_launcher_worker_refuses_before_sigkill(self):
        self.reject('launcher-migration-worker.py')
    def test_launcher_tools_refuse_before_directory_exchange(self):
        self.reject('launcher-tools-upgrade.py')
    def test_launcher_runner_refuses_before_qemu(self):
        self.reject('launcher-migration-runner.py')
    def test_launcher_overlay_refuses_before_fuse_or_mount(self):
        self.reject('prepare-launcher-overlay.py')
    def test_launcher_root_preparer_refuses_live_root(self):
        import importlib.util
        path=Path(__file__).parent.parent/'scripts/test-fixtures/prepare-launcher-root.py'
        spec=importlib.util.spec_from_file_location('rejected_launcher_prepare',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with patch.object(Path,'write_text',side_effect=AssertionError('No writes')):
            with self.assertRaises(ValueError):module.prepare(Path('/'))
    def test_launcher_revision_refuses_live_root(self):
        import importlib.util
        path=Path(__file__).parent.parent/'scripts/test-fixtures/prepare-launcher-root.py'
        spec=importlib.util.spec_from_file_location('rejected_launcher_revision',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with patch.object(Path,'write_text',side_effect=AssertionError('No writes')):
            with self.assertRaises(ValueError):module.revise(Path('/'))
