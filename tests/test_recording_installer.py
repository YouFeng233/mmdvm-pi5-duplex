import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch
from dmr_dashboard.recording_component import EXPECTED,installed
spec=importlib.util.spec_from_file_location('recording_installer',Path(__file__).parent.parent/'scripts/install-recording-component.py')
installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)

class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.commands=[]
        self.account=types.SimpleNamespace(pw_uid=os.geteuid(),pw_gid=os.getegid())
        interface=self.root/'opt/dmr-dashboard/dmr_dashboard/recording-interface.json';interface.parent.mkdir(parents=True)
        interface.write_text('{"schema":1,"rpc_schema":1,"local_store_schema":1,"decoder_abi":1,"archive_pause_schema":1}')
        (interface.parent/'recording-system-interface.json').write_text('{"schema":1,"persistent_system_fence_schema":1}')
        self.runtime=patch('dmr_dashboard.recording_component.maintenance_ready',return_value=True);self.runtime.start()
    def tearDown(self):self.runtime.stop();self.temp.cleanup()
    def command(self,command,**kwargs):
        self.commands.append(command)
        return subprocess.CompletedProcess(command,0,'','')
    def test_legacy_runtime_refused_before_component_or_service_changes(self):
        with patch('dmr_dashboard.recording_component.maintenance_ready',return_value=False):
            with self.assertRaises(ValueError):installer.install(self.root,runner=self.command,account=self.account)
        self.assertFalse((self.root/'etc/systemd/system/dmr-recording.service').exists())
        self.assertEqual(self.commands,[])
    def test_generic_runtime_recording_flag_does_not_replace_system_update_support(self):
        self.runtime.stop()
        from dmr_dashboard.recording_component import maintenance_ready
        folder=self.root/'usr/lib/dmr-updater';folder.mkdir(parents=True)
        (folder/'runtime.json').write_text('{"recording_maintenance_schema":1}')
        module=folder/'dmr_dashboard/system_updates.py';module.parent.mkdir()
        module.write_text('# Legacy system updater without recorder coordination\n')
        with patch('dmr_dashboard.update_admin.runtime_ready',return_value=True):
            self.assertFalse(maintenance_ready(self.root))
            module.write_text('\nRECORDING_SYSTEM_MAINTENANCE_SCHEMA = 1\n')
            self.assertTrue(maintenance_ready(self.root))
    def test_system_fence_capability_required_before_component_changes(self):
        (self.root/'opt/dmr-dashboard/dmr_dashboard/recording-system-interface.json').unlink()
        with self.assertRaises(ValueError):installer.install(self.root,runner=self.command,account=self.account)
        self.assertFalse((self.root/'etc/systemd/system/dmr-recording.service').exists());self.assertEqual(self.commands,[])
    def test_unsupported_application_refused_before_component_changes(self):
        (self.root/'opt/dmr-dashboard/dmr_dashboard/recording-interface.json').unlink()
        with self.assertRaises(ValueError):installer.install(self.root,runner=self.command,account=self.account)
        self.assertFalse((self.root/'etc/systemd/system/dmr-recording.service').exists());self.assertEqual(self.commands,[])
    def test_deploy_units_match_root_installer_trust_bytes(self):
        repo=Path(__file__).parent.parent
        for name,expected in EXPECTED.items():
            source=repo/('deploy/dmr-recording.tmpfiles' if name.endswith('.conf') else 'deploy/systemd/'+Path(name).name)
            self.assertEqual(source.read_text(encoding='utf-8').encode(),expected)
    def test_same_inode_write_lock_and_no_radio_or_reboot_command(self):
        path=self.root/'run/lock/dmr-recording-writes.lock';path.parent.mkdir(parents=True)
        path.write_bytes(b'');path.chmod(0o600);before=path.stat().st_ino
        result=installer.install(self.root,runner=self.command,account=self.account)
        self.assertTrue(installed(self.root));self.assertTrue(result['recording_setting_unchanged'])
        self.assertEqual(path.stat().st_ino,before);self.assertEqual(path.stat().st_mode&0o777,0o640)
        self.assertEqual(self.commands,[
            ['/usr/bin/systemctl','daemon-reload'],
            ['/usr/bin/systemctl','start','dmr-recording-prepare.service'],
            ['/usr/bin/systemctl','enable','dmr-recording.service']])
        self.assertFalse(result['radio_restarted']);self.assertFalse(result['rebooted'])
    def test_unknown_component_file_refused_before_other_unit_writes(self):
        bad=self.root/'etc/systemd/system/dmr-recording.service';bad.parent.mkdir(parents=True);bad.write_text('foreign')
        with self.assertRaises(ValueError):installer.install(self.root,runner=self.command,account=self.account)
        self.assertEqual(bad.read_text(),'foreign');self.assertEqual(self.commands,[])
        self.assertFalse((self.root/'etc/systemd/system/dmr-recording-prepare.service').exists())
    def test_idempotent_installer_preserves_existing_configuration(self):
        config=self.root/'etc/mmdvm-dmr/recording.json';config.parent.mkdir(parents=True);config.write_text('sentinel')
        installer.install(self.root,runner=self.command,account=self.account)
        installer.install(self.root,runner=self.command,account=self.account)
        self.assertEqual(config.read_text(),'sentinel')
        self.assertTrue(installed(self.root))
