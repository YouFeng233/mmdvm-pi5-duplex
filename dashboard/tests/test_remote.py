import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard.remote import RemoteConfig,origin

class RemoteTests(unittest.TestCase):
    def test_coexisting_origins_and_secret_not_in_commands_or_result(self):
        with tempfile.TemporaryDirectory() as directory:
            config=RemoteConfig(Path(directory),dry_run=True)
            config.set_origins(add=['https://PI.Example.ts.net:443'])
            token='A'*80
            result=config.cloudflare(token,'https://dmr.example.net')
            self.assertEqual(result['origins'],['https://dmr.example.net','https://pi.example.ts.net'])
            self.assertNotIn(token,json.dumps(result)+json.dumps(config.commands))
            path=Path(directory)/'etc/cloudflared/token'
            self.assertEqual(path.read_text().strip(),token)
            if os.name=='posix':
                self.assertEqual(path.stat().st_mode&0o777,0o640)
            self.assertNotIn(['systemctl','disable','tailscaled.service'],config.commands)
            config.set_origins(remove=['https://dmr.example.net'])
            self.assertEqual(config.origins(),['https://pi.example.ts.net'])

    def test_invalid_origin_or_token_never_creates_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            config=RemoteConfig(Path(directory),dry_run=True)
            for url in ('http://dmr.example.net','https://example.net/path','https://user:pass@example.net','https://example.net\nPATH=x','https://example.net:99999'):
                with self.subTest(url=url),self.assertRaises(ValueError):
                    config.cloudflare('A'*80,url)
            with self.assertRaises(ValueError):
                config.cloudflare('A'*80+'\n','https://dmr.example.net')
            self.assertFalse((Path(directory)/'etc/cloudflared/token').exists())
            self.assertFalse(config.commands)

    def test_restart_failure_restores_old_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            config=RemoteConfig(Path(directory),dry_run=True)
            config.set_origins(add=['https://pi.example.ts.net'])
            path=Path(directory)/'etc/dmr-dashboard/environment'
            path.write_text(path.read_text()+'EXISTING_OPTION=value\n')
            old=path.read_bytes()
            with patch.object(config,'run',side_effect=subprocess.CalledProcessError(1,['systemctl'])):
                with self.assertRaises(subprocess.CalledProcessError):
                    config.set_origins(add=['https://dmr.example.net'])
            self.assertEqual(path.read_bytes(),old)
            config.set_origins(add=['https://dmr.example.net'])
            self.assertIn('EXISTING_OPTION=value',path.read_text())
    def test_cloudflare_restart_failure_restores_old_token_and_origins(self):
        with tempfile.TemporaryDirectory() as directory:
            config=RemoteConfig(Path(directory),dry_run=True)
            config.cloudflare('A'*80,'https://old.example.net')
            environment=Path(directory)/'etc/dmr-dashboard/environment'
            before=environment.read_bytes()
            def fail_cloudflare(args,**kwargs):
                if args==['systemctl','restart','dmr-cloudflared.service']:
                    raise subprocess.CalledProcessError(1,args)
            with patch.object(config,'run',side_effect=fail_cloudflare):
                with self.assertRaises(subprocess.CalledProcessError):
                    config.cloudflare('B'*80,'https://new.example.net')
            self.assertEqual(environment.read_bytes(),before)
            self.assertEqual((Path(directory)/'etc/cloudflared/token').read_text().strip(),'A'*80)

    def test_homelab_connector_keeps_dashboard_and_tailscale_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            config=RemoteConfig(Path(directory),dry_run=True)
            config.set_origins(add=['https://pi.example.ts.net'])
            environment=Path(directory)/'etc/dmr-dashboard/environment'
            before=environment.read_bytes();config.commands.clear()
            result=config.cloudflare('A'*80)
            self.assertEqual(environment.read_bytes(),before)
            self.assertEqual(result['origins'],['https://pi.example.ts.net'])
            self.assertEqual(config.commands,[['systemctl','enable','--now','dmr-cloudflared.service'],['systemctl','restart','dmr-cloudflared.service']])
            self.assertNotIn('A'*80,json.dumps(result)+json.dumps(config.commands))

    def test_web_binding_uses_image_boot_preset_without_enabling_remote_admin(self):
        with tempfile.TemporaryDirectory() as directory:
            config = RemoteConfig(Path(directory), dry_run=True)
            config.configure_cloudflare("A" * 80)
            self.assertEqual(config.commands, [["systemctl", "restart", "dmr-cloudflared.service"]])
            self.assertEqual(config.origins(), [])
            self.assertTrue(config.connector_status()["configured"])

    def test_homelab_connector_failure_restores_token_without_dashboard_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            config=RemoteConfig(Path(directory),dry_run=True)
            config.cloudflare('A'*80)
            calls=[]
            def fail(args,**kwargs):
                calls.append(args)
                if args==['systemctl','restart','dmr-cloudflared.service']:
                    raise subprocess.CalledProcessError(1,args)
            with patch.object(config,'run',side_effect=fail):
                with self.assertRaises(subprocess.CalledProcessError):config.cloudflare('B'*80)
            self.assertEqual((Path(directory)/'etc/cloudflared/token').read_text().strip(),'A'*80)
            self.assertFalse((Path(directory)/'etc/dmr-dashboard/environment').exists())
            self.assertFalse(any('dmr-dashboard.service' in command for command in calls))
