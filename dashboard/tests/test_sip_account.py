import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from dmr_dashboard import sip_account as a

PROFILE = dict(provider="custom",username="fixture-user",auth="test-uid",password="fixture-password",
               server="192.168.1.8",domain="test.invalid",port=5061,transport="tcp")


class AccountTest(unittest.TestCase):
    def test_encoding(self):
        info, data = a.encode(PROFILE)
        self.assertEqual(data.splitlines(),[b"profile-v1",b"fixture-password",b"192.168.1.8",b"5061",
                                           b"tcp",b"fixture-user",b"test-uid",b"test.invalid"])
        self.assertNotIn("fixture",json.dumps(info))
        for item in [dict(server="sip:abc"),dict(server="1.2.3.4:10"),dict(server="224.0.0.1"),
                     dict(server="127.0.0.1"),dict(server="0.0.0.0"),dict(server="w@z"),dict(server="x\na"),
                     dict(password="x\ry"),dict(transport="tls"),dict(port=True),dict(port=65536),
                     dict(domain="a;b"),dict(username="bad name"),dict(auth="bad:pass"),dict(extra=True)]:
            with self.assertRaises(ValueError):
                a.encode({**PROFILE,**item})
        for provider in a.PROVIDERS:
            info, data = a.encode(dict(PROFILE,provider=provider,auth="",domain=""))
            self.assertEqual(data.splitlines()[6:], [b"fixture-user",b"192.168.1.8"])

    def test_factory_account_without_existing_line(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root/"etc/mmdvm-dmr"
            directory.mkdir(parents=True)
            dest = root/"etc/credstore.encrypted/dmr-sip-line"
            dest.parent.mkdir()
            unit = root/"etc/systemd/system"/a.SWITCH
            unit.parent.mkdir(parents=True)
            unit.touch()
            controller = SimpleNamespace(root=directory,maintenance_root=root,dry_run=False)
            status = dict(state="stopped",autostart=False)
            def submit(action, **params):
                a.edit(controller,dict(action=action,revision=a.view(directory)["revision"],**params))
            with patch.object(a,"seal",return_value="sealed-fixture"), patch.object(
                    a,"line_status",return_value=status), patch.object(a,"system") as system:
                self.assertFalse(a.view(directory)["has_original"])
                self.assertIsNone(a.view(directory)["active"])
                submit("save",name="home",profile=PROFILE)
                system.assert_not_called()
                with self.assertRaises(ValueError):
                    submit("enable",id="original")
                for success in (False,True):
                    submit("enable",id="1")
                    with patch.object(a,"restart",return_value=success):
                        a.switch(root)
                    self.assertEqual(dest.exists(),success)
                    self.assertEqual(a.view(directory)["active"],"1" if success else None)
                    self.assertFalse(a.view(directory)["has_original"])
                self.assertEqual(dest.read_bytes(),b"sealed-fixture")
                status.update(state="standby",autostart=True)
                submit("disable",id="1")
                a.switch(root)
                self.assertFalse(dest.exists())
                self.assertEqual(len(a.view(directory)["accounts"]),1)
                self.assertIsNone(a.view(directory)["active"])

    def test_multiple_accounts_and_switch(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root/"etc/mmdvm-dmr"
            directory.mkdir(parents=True)
            dest = root/"etc/credstore.encrypted/dmr-sip-line"
            dest.parent.mkdir()
            dest.write_bytes(b"old\n")
            unit = root/"etc/systemd/system"/a.SWITCH
            unit.parent.mkdir(parents=True)
            unit.touch()
            controller = SimpleNamespace(root=directory,maintenance_root=root,dry_run=False)
            status = {"state":"standby","autostart":True}
            def submit(action, **params):
                rev = a.load(directory).get("revision")
                return a.edit(controller,dict(action=action,revision=rev,**params))["account"]
            with patch.object(a,"seal",side_effect=["one","two"]), patch.object(a,"line_status",return_value=status), patch.object(a,"system") as system:
                system.return_value.stdout = b"activating"
                submit("save",name="home",profile=PROFILE)
                data = submit("save",name="office",profile=dict(PROFILE,username="office123"))
                self.assertEqual(len(data["accounts"]),2)
                self.assertNotIn("fixture",json.dumps(data))
                self.assertNotIn("sealed",json.dumps(data))
                self.assertNotIn(b"fixture",(directory/a.PROFILE).read_bytes())
                self.assertFalse(system.called)
                with self.assertRaises(ValueError):
                    submit("save",name="",profile=PROFILE)
                with self.assertRaises(ValueError):
                    a.edit(controller,dict(action="enable",revision=None,id="1"))
                for key in ("original","../2"):
                    with self.assertRaises(ValueError):
                        submit("delete",id=key)
                status["state"]="in-call"
                with self.assertRaises(ValueError):
                    submit("disable",id="original")
                status["state"]="standby"
                def apply(key,results):
                    submit("enable",id=key)
                    with self.assertRaises(ValueError):
                        submit("enable",id=key)
                    with patch.object(a,"restart",side_effect=results):
                        a.switch(root)
                    return a.view(directory)
                self.assertEqual(apply("1",[True])["active"],"1")
                self.assertEqual(dest.read_bytes(),b"one")
                with self.assertRaises(ValueError):
                    submit("delete",id="1")
                self.assertEqual(apply("2",[False,True])["state"],"restored")
                self.assertEqual(dest.read_bytes(),b"one")
                self.assertEqual(apply("2",[True])["active"],"2")
                self.assertEqual(dest.read_bytes(),b"two")
                submit("disable",id="2")
                a.switch(root)
                system.assert_called_with("disable","--now",a.LINE,timeout=45)
                self.assertIsNone(a.view(directory)["active"])
                status.update(state="stopped",autostart=False)
                self.assertEqual(apply("2",[False])["state"],"not-registered")
                self.assertEqual(dest.read_bytes(),b"old\n")
                self.assertEqual(apply("original",[True])["active"],"original")
                system.assert_called_with("enable",a.LINE,timeout=15)
                self.assertEqual(dest.read_bytes(),b"old\n")
                self.assertEqual(len(submit("delete",id="2")["accounts"]),1)
