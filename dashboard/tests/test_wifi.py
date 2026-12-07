from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard import wifi

VALID={'ssid':'Test:Café;WiFi','password':' test\\password#1 ','hidden':False}

class WifiTests(unittest.TestCase):
    def test_validation_byte_limits_and_keyfile(self):
        identity,text=wifi.profile(VALID)
        self.assertIn('ssid=84;101;115;116;58;',text)
        self.assertIn('psk=\\stest\\\\password#1\\s',text)
        self.assertNotIn('[wifi]\nmode=infrastructure\nssid='+VALID['ssid'],text)
        for change in ({'ssid':'x\n[evil]'}, {'ssid':'汉'*11}, {'password':'short'}, {'hidden':1}, {'arbitrary':'command'}):
            with self.subTest(change=change),self.assertRaises(ValueError):wifi.validate({**VALID,**change})
        self.assertEqual(wifi.split_fields(r'*:Test\:SSID:75:WPA2'),['*','Test:SSID','75','WPA2'])

    def test_country_is_explicit_and_allowlisted(self):
        from dmr_dashboard.wifi_country import validate_country
        self.assertEqual(validate_country('AU'),'AU')
        self.assertEqual(validate_country('CN'),'CN')
        for value in ('','au','ZZ','AU;reboot',None):
            with self.assertRaises(ValueError):validate_country(value)

    def test_secret_stays_out_of_process_arguments_and_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);identity,text=wifi.profile(VALID);path=root/('dmr-wifi-'+identity+'.nmconnection')
            old=b'previous-root-private-profile';path.write_bytes(old)
            previous='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';calls=[]
            def command(args,timeout=10):
                calls.append(args)
                if args[:3]==['--wait','20','connection']:raise subprocess.CalledProcessError(1,args)
                if args[-1]=='--active':return subprocess.CompletedProcess(args,0,previous+':802-11-wireless\n','')
                return subprocess.CompletedProcess(args,0,'','')
            with patch.object(wifi,'command',side_effect=command):result=wifi.connect(VALID,root)
            self.assertFalse(result['ok']);self.assertEqual(path.read_bytes(),old)
            self.assertIn(['--wait','10','connection','up','uuid',previous],calls)
            self.assertTrue(all(VALID['password'] not in ' '.join(args) for args in calls))

    @unittest.skipUnless(shutil.which('nmcli'),'NetworkManager offline parser is a Linux runtime check')
    def test_native_networkmanager_accepts_profile_without_touching_network(self):
        _,text=wifi.profile(VALID)
        result=subprocess.run(['nmcli','--offline','connection','modify','connection.autoconnect','no'],input=text,capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        ssid_line=next(line for line in text.splitlines() if line.startswith('ssid='))
        self.assertIn(ssid_line,result.stdout)
        try:from gi.repository import GLib
        except ImportError:self.skipTest('GLib keyfile parser unavailable')
        keyfile=GLib.KeyFile()
        keyfile.load_from_data(result.stdout,len(result.stdout.encode()),GLib.KeyFileFlags.NONE)
        self.assertEqual(keyfile.get_string('wifi-security','psk'),VALID['password'])
