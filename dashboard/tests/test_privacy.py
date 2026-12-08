import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard.privacy import PrivacyManager, MAGIC, FILES
from dmr_dashboard.control import Controller

KEY = bytes(range(32)).hex()
VALID = {'callsign':'TEST1','dmr_id':1000001}

class Service:
    def __init__(self): self.active=True; self.calls=[]; self.fail_start=False; self.fail_stop=False; self.capable=True
    def __call__(self,args,**kwargs):
        self.calls.append(args)
        if args[-1]=='--capabilities':
            caps=dict(schema=1,rf_privacy_downlink=True,algorithm='dmra-aes256',experimental=True,reverse_decryption=False)
            if self.capable:caps['privacy_transaction_guard']=True
            return subprocess.CompletedProcess(args,0,json.dumps(caps),'')
        action=args[1]
        if action=='stop':
            if self.fail_stop:raise subprocess.CalledProcessError(1,args)
            self.active=False
        if action=='start':
            if self.fail_start:self.fail_start=False;raise subprocess.CalledProcessError(1,args)
            self.active=True
        return subprocess.CompletedProcess(args,0 if action!='is-active' or self.active else 3,b'',b'')

class PrivacyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.controller=Controller(self.root,dry_run=True);self.controller.execute({'operation':'apply','settings':VALID})
        self.service=Service()
        self.manager=PrivacyManager(self.root,owner_uid=os.getuid(),owner_gid=os.getgid(),runner=self.service)
        self.controller._privacy_manager=self.manager
    def tearDown(self):self.temp.cleanup()
    def apply(self,**fields):return self.manager.apply({'enabled':True,'key_id':1,'key_hex':KEY,**fields})
    def snapshot(self):return {name:(self.root/name).read_bytes() if (self.root/name).exists() else None for name in FILES}
    def test_key_permissions_redaction_and_service_order(self):
        before=self.snapshot();result=self.apply()
        self.assertTrue(result['enabled']);self.assertTrue(result['host_restarted']);self.assertNotIn(KEY,json.dumps(result))
        self.assertEqual((self.root/'RFPrivacy.key').read_bytes(),MAGIC+b'\x01'+bytes(range(32)))
        self.assertEqual((self.root/'RFPrivacy.key').stat().st_mode&0o7777,0o600)
        self.assertEqual((self.root/'Privacy.json').stat().st_mode&0o7777,0o600)
        actions=[a[1] for a in self.service.calls if a[0]=='systemctl'];self.assertLess(actions.index('stop'),actions.index('start'))
        self.assertFalse(self.manager.pending.exists());self.assertIn('PrivacyEnable=1', (self.root/'Host.ini').read_text())
        self.assertNotIn(KEY,(self.root/'settings.json').read_text());self.assertNotIn(KEY,json.dumps(self.controller.execute({'operation':'get'})))
        self.assertNotEqual(before,self.snapshot())
    def test_blank_preserves_and_id_change_restarts(self):
        self.apply();old=(self.root/'RFPrivacy.key').read_bytes();self.service.calls=[]
        result=self.apply(key_hex='');self.assertFalse(result['host_restarted'])
        self.assertFalse(any(a[0]=='systemctl' for a in self.service.calls))
        self.apply(key_hex='',key_id=7);self.assertEqual((self.root/'RFPrivacy.key').read_bytes(),old[:8]+b'\x07'+old[9:])
    def test_disable_preserves_and_explicit_delete(self):
        self.apply();old=(self.root/'RFPrivacy.key').read_bytes()
        self.apply(enabled=False,key_hex='');self.assertEqual((self.root/'RFPrivacy.key').read_bytes(),old)
        self.assertNotIn('PrivacyEnable=',(self.root/'Host.ini').read_text())
        self.apply(enabled=False,key_hex='',delete_key=True);self.assertFalse((self.root/'RFPrivacy.key').exists())
    def test_invalid_inputs_do_not_change_files(self):
        before=self.snapshot()
        for changes in ({'key_hex':'short'},{'enabled':1},{'key_id':True},{'key_id':256},{'enabled':True,'delete_key':True},{'key_hex':None},{'unknown':KEY},{'key_hex':'','enabled':True}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.apply(**changes)
            self.assertEqual(self.snapshot(),before);self.assertFalse(self.manager.pending.exists())
    def test_missing_capability_blocks_enable(self):
        self.service.capable=False;before=self.snapshot()
        self.assertFalse(self.manager.status()['capable'])
        with self.assertRaises(ValueError):self.apply()
        self.assertEqual(self.snapshot(),before)
    def test_failure_restores_key_policy_and_host(self):
        self.apply();old=self.snapshot();self.service.fail_start=True
        with self.assertRaisesRegex(ValueError,'已恢复'):self.apply(key_hex='ff'*32)
        self.assertEqual(self.snapshot(),old);self.assertTrue(self.service.active);self.assertFalse(self.manager.pending.exists())
    def test_write_failure_rolls_back(self):
        old=self.snapshot();original=self.manager._write;failed=False
        def write(name,data):
            nonlocal failed
            if name=='Privacy.json' and not failed:failed=True;raise OSError('test write failure')
            return original(name,data)
        with patch.object(self.manager,'_write',side_effect=write),self.assertRaisesRegex(ValueError,'已恢复'):self.apply()
        self.assertEqual(self.snapshot(),old);self.assertFalse(self.manager.pending.exists());self.assertTrue(self.service.active)
    def test_failed_stop_keeps_old_files_and_recoverable_marker(self):
        old=self.snapshot();self.service.fail_stop=True
        with self.assertRaises(ValueError):self.apply()
        self.assertEqual(self.snapshot(),old);self.assertTrue(self.manager.pending.exists())
        self.assertNotIn(KEY,json.dumps(self.manager.status()))
        self.service.fail_stop=False;self.assertTrue(self.manager.recover());self.assertEqual(self.snapshot(),old)
    def test_inactive_host_stays_inactive(self):
        self.service.active=False;result=self.apply();self.assertFalse(result['host_restarted']);self.assertFalse(self.service.active)
    def test_normal_save_preserves_enabled_policy_and_key(self):
        self.apply();key=(self.root/'RFPrivacy.key').read_bytes()
        result=self.controller.execute({'operation':'apply','settings':{'color_code':3}})
        self.assertTrue(result['radio_restarted']);self.assertIn('PrivacyEnable=1',(self.root/'Host.ini').read_text())
        self.assertIn('ColorCode=3',(self.root/'Host.ini').read_text());self.assertEqual((self.root/'RFPrivacy.key').read_bytes(),key)
    def test_private_path_rejections_never_echo_key(self):
        self.apply();key=self.root/'RFPrivacy.key';key.chmod(0o644)
        self.assertFalse(self.manager.status()['key_valid'])
        with self.assertRaises(ValueError) as failure:self.apply(key_hex='')
        self.assertNotIn(KEY,str(failure.exception));key.chmod(0o600)
        key.rename(self.root/'target');key.symlink_to(self.root/'target')
        self.assertFalse(self.manager.status()['key_valid'])
    def test_interruption_recovery_at_every_file_commit(self):
        class Crash(BaseException):pass
        for cut in range(1,6):
            with self.subTest(cut=cut),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);c=Controller(root,dry_run=True);c.execute({'operation':'apply','settings':VALID})
                service=Service();m=PrivacyManager(root,owner_uid=os.getuid(),owner_gid=os.getgid(),runner=service)
                old={n:(root/n).read_bytes() if (root/n).exists() else None for n in FILES};original=m._write;writes=0
                def interrupted(name,data):
                    nonlocal writes
                    original(name,data);writes+=1
                    if writes==cut:raise Crash()
                with patch.object(m,'_write',side_effect=interrupted),self.assertRaises(Crash):m.apply({'enabled':True,'key_id':1,'key_hex':KEY})
                restart=PrivacyManager(root,owner_uid=os.getuid(),owner_gid=os.getgid(),runner=service)
                if cut<5:
                    self.assertTrue(restart.pending.exists());self.assertEqual(restart.pending.stat().st_mode&0o777,0o600)
                    self.assertTrue(restart.recover());self.assertEqual({n:(root/n).read_bytes() if (root/n).exists() else None for n in FILES},old)
                else:self.assertFalse(restart.recover());self.assertTrue(restart.status()['enabled'])
                self.assertFalse(restart.pending.exists())
    def test_invalid_recovery_marker_stays_blocked(self):
        self.manager._write(self.manager.pending.name,b'{"schema":1}')
        with self.assertRaises(ValueError):self.manager.recover()
        self.assertTrue(self.manager.pending.exists())

    def test_retry_after_recovery_requires_fresh_review(self):
        old=self.snapshot();journal=self.manager._journal(old,True)
        self.manager._write(self.manager.pending.name,journal)
        with self.assertRaisesRegex(ValueError,'刷新'):self.apply()
        self.assertEqual(self.snapshot(),old);self.assertFalse(self.manager.pending.exists())


class ControlReplyTests(unittest.TestCase):
    def test_closed_truncated_or_malformed_reply_is_transport_failure(self):
        from dmr_dashboard.control import request
        for payload in (b'',b'{"ok":tr',b'not-json\n',b'[]\n'):
            with self.subTest(payload=payload),patch('dmr_dashboard.control.socket.socket') as socket_factory:
                client=socket_factory.return_value.__enter__.return_value
                client.recv.side_effect=[payload,b'']
                with self.assertRaises(ConnectionError):request('privacy_status')
    def test_valid_field_error_is_preserved_as_a_response(self):
        from dmr_dashboard.control import request
        with patch('dmr_dashboard.control.socket.socket') as socket_factory:
            client=socket_factory.return_value.__enter__.return_value
            client.recv.return_value=b'{"ok":false,"error":"invalid field"}\n'
            self.assertEqual(request('privacy_status'),{'ok':False,'error':'invalid field'})
