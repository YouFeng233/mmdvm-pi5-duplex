"""Real signatures/HTTPS, protected channel and download-maintenance boundaries."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
from dmr_dashboard import update_bundle as bundles,update_channel as channel

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Linux signed channel fixtures')
class UpdateChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_update_bundle import UpdateBundleTests
        UpdateBundleTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        from test_update_bundle import UpdateBundleTests
        UpdateBundleTests.setUp(self);self.trust=UpdateBundleTests.trust(self)
        self.config=self.trust/'channel.json'
        self.value={'schema':1,'product':bundles.PRODUCT,'name':'preview','key_id':bundles._public_key(self.public.read_bytes()),'bundle_url':'https://updates.invalid/latest.zip'}
        self.save()
    def tearDown(self):self.temp.cleanup()
    def save(self):self.config.write_text(json.dumps(self.value));self.config.chmod(0o644)
    def result(self):return json.loads((self.root/'var/lib/dmr-updates/fetch-result.json').read_text())
    def test_real_https_channel_download_is_verified_without_install_or_config_changes(self):
        payload=self.package.read_bytes();hits=[]
        class Handler(BaseHTTPRequestHandler):
            def do_GET(s):
                hits.append(s.path);s.send_response(200);s.send_header('Content-Length',str(len(payload)));s.end_headers();s.wfile.write(payload)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(str(Path(self.keys.name)/'tls.crt'),str(Path(self.keys.name)/'tls.pem'))
        server.socket=tls.wrap_socket(server.socket,server_side=True)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.value['bundle_url']='https://localhost:'+str(server.server_port)+'/latest.zip';self.save()
        context=ssl.create_default_context(cafile=str(Path(self.keys.name)/'tls.crt'))
        try:
            with patch.object(bundles.ssl,'create_default_context',return_value=context):
                result=channel.fetch_channel(self.root)
                before=set((self.root/'var/lib/dmr-updates/staging').iterdir())
                sequence=self.root/'var/lib/dmr-updates/state.json';sequence.write_text(json.dumps({'schema':1,'highest_sequence':17}))
                current=channel.fetch_channel(self.root)
                self.assertTrue(current['no_update']);self.assertNotIn('staged_id',current)
                self.assertEqual(set((self.root/'var/lib/dmr-updates/staging').iterdir()),before)
                self.assertEqual(current,self.result())
                payload=b'INVALID SIGNATURE ARCHIVE'
                with self.assertRaises(ValueError):channel.fetch_channel(self.root)
                self.assertFalse(self.result()['ok']);sequence.unlink()
        finally:server.shutdown();server.server_close();thread.join(timeout=2)
        self.assertEqual(hits,['/latest.zip','/latest.zip','/latest.zip']);self.assertTrue(result['ok'])
        self.assertEqual(result['version'],self.version);self.assertEqual(result['sequence'],17)
        self.assertTrue((self.root/'var/lib/dmr-updates/staging'/result['staged_id']/'.archive.zip').is_file())
        self.assertFalse((self.root/'var/lib/dmr-updates/state.json').exists())
        self.assertEqual((self.root/'etc/mmdvm-dmr/settings.json').read_text(),'LOCAL-BM-SECRET')
        self.assertNotIn('https',json.dumps(result))
    def test_bad_channel_or_missing_trust_never_opens_network(self):
        original=dict(self.value)
        cases=[{'schema':True},{'key_id':'0'*64},{'product':'other'},{'name':'arbitrary'},{'bundle_url':'http://updates.invalid/x'},{'bundle_url':'https://user:secret@updates.invalid/x'},{'extra':'command'}]
        with patch.object(bundles,'download_and_stage') as download:
            for change in cases:
                self.value={**original,**change};self.save()
                with self.subTest(change=change),self.assertRaises(ValueError):channel.fetch_channel(self.root)
            self.value=original;self.save();(self.trust/'release-ed25519.der').unlink()
            with self.assertRaises(OSError):channel.fetch_channel(self.root)
            download.assert_not_called()
    def test_pending_or_corrupt_job_refuses_before_network(self):
        base=self.root/'var/lib/dmr-updates';base.mkdir(parents=True)
        with patch.object(bundles,'download_and_stage') as download:
            for name in ('pending.json','job.json'):
                p=base/name;p.write_text('corrupt')
                with self.assertRaises(ValueError):channel.fetch_channel(self.root)
                p.unlink()
            download.assert_not_called()
    def test_failure_record_hides_url_credentials_and_verifier_output(self):
        with patch.object(bundles,'download_and_stage',side_effect=ValueError('SYNTHETIC-PRIVATE-OUTPUT')):
            with self.assertRaises(ValueError) as caught:channel.fetch_channel(self.root)
        self.assertNotIn('PRIVATE',str(caught.exception));self.assertEqual(self.result(),{'schema':1,'ok':False})
    def test_channel_change_during_download_is_rejected(self):
        def download(url,root,**kwargs):
            result=bundles.stage_bundle(self.package,root)
            self.value['name']='stable';self.save();return result
        with patch.object(bundles,'download_and_stage',side_effect=download),self.assertRaises(ValueError):channel.fetch_channel(self.root)
        self.assertFalse(self.result()['ok'])
    def test_link_or_writable_channel_is_refused(self):
        with patch.object(bundles,'download_and_stage') as download:
            self.config.chmod(0o666)
            with self.assertRaises(ValueError):channel.fetch_channel(self.root)
            self.config.unlink();self.config.symlink_to(self.package)
            with self.assertRaises(ValueError):channel.fetch_channel(self.root)
            download.assert_not_called()
    def test_network_wait_excludes_installers_but_not_configuration_readers(self):
        def download(url,root,**kwargs):
            code="from pathlib import Path;from dmr_dashboard.maintenance import configuration_lock;root=Path("+repr(str(root))+")\nwith configuration_lock(root/'run/lock/dmr-config.lock',timeout=0.1):pass\ntry:\n with configuration_lock(root/'run/lock/dmr-updates.lock',timeout=0.1):raise RuntimeError('unlocked')\nexcept OSError:pass\n"
            result=subprocess.run([sys.executable,'-B','-c',code],capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr)
            return bundles.stage_bundle(self.package,root)
        with patch.object(bundles,'download_and_stage',side_effect=download):self.assertTrue(channel.fetch_channel(self.root)['ok'])
