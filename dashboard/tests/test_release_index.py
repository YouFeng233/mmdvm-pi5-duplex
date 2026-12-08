"""Real Ed25519 and loopback HTTPS for signed release discovery."""
import base64
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import threading
import time
import unittest
from unittest.mock import patch
from dmr_dashboard import release_index as index,update_bundle as bundles,update_channel as channel

@unittest.skipUnless(os.name=='posix' and Path('/usr/bin/openssl').is_file(),'Linux signed index fixtures')
class ReleaseIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_update_bundle import UpdateBundleTests
        UpdateBundleTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.keys.cleanup()
    def setUp(self):
        from test_update_bundle import UpdateBundleTests
        UpdateBundleTests.setUp(self);self.trust=UpdateBundleTests.trust(self)
        self.now=int(time.time());self.output=self.root/'index.json'
        index.build_index(self.package,self.private,self.output,'https://updates.invalid/package.zip','preview',now=self.now)
        self.raw=self.output.read_bytes();self.meta=index.verify_index(self.raw,self.public.read_bytes(),'preview',now=self.now)
        self.config=self.trust/'channel.json'
        self.config.write_text(json.dumps({'schema':1,'product':bundles.PRODUCT,'name':'preview','key_id':self.meta['key_id'],'index_url':'https://updates.invalid/index.json'}))
    def tearDown(self):self.temp.cleanup()
    def signed(self,value):
        metadata=json.dumps(value,sort_keys=True).encode();message=self.root/'message';signature=self.root/'signature';message.write_bytes(metadata)
        bundles._openssl(['pkeyutl','-sign','-rawin','-inkey',str(self.private),'-in',str(message),'-out',str(signature)])
        return json.dumps({'metadata':base64.b64encode(metadata).decode(),'signature':base64.b64encode(signature.read_bytes()).decode()}).encode()
    def fetch(self,raw=None):
        with patch.object(index,'download_index',return_value=raw or self.raw),patch.object(bundles,'download_and_stage',side_effect=lambda url,root,**kwargs:bundles.stage_bundle(self.package,root)) as download:
            result=channel.fetch_channel(self.root)
        return result,download
    def test_producer_actual_signature_binds_bundle_and_refuses_overwrite(self):
        self.assertEqual(self.meta['sequence'],17);self.assertEqual(self.meta['version'],self.version)
        self.assertEqual(self.meta['archive_sha256'],bundles.hashlib.sha256(self.package.read_bytes()).hexdigest())
        self.assertEqual(self.meta['expires_at']-self.meta['issued_at'],30*24*3600)
        with self.assertRaises(FileExistsError):index.build_index(self.package,self.private,self.output,'https://updates.invalid/x','preview')
        self.assertEqual(self.output.read_bytes(),self.raw)
        for days in (0,91,True):
            with self.assertRaises(ValueError):index.build_index(self.package,self.private,self.root/'never.json','https://updates.invalid/x','preview',validity_days=days)
        with self.assertRaises(ValueError):index.verify_index(self.raw,self.other.read_bytes(),'preview',now=self.now)
        with self.assertRaises(ValueError):index.verify_index(self.raw,self.public.read_bytes(),'stable',now=self.now)
    def test_signature_tampering_encoding_and_envelope_limits(self):
        envelope=json.loads(self.raw);envelope['signature']=base64.b64encode(b'x'*64).decode()
        cases=[json.dumps(envelope).encode(),b'{"metadata":"!","signature":"!"}',b'{}',b'x'*(index.MAX_INDEX+1),b'{"metadata":"a","metadata":"b","signature":"c"}']
        envelope=json.loads(self.raw);envelope['extra']='command';cases.append(json.dumps(envelope).encode())
        for raw in cases:
            with self.subTest(raw=raw[:40]),self.assertRaises(ValueError):index.verify_index(raw,self.public.read_bytes(),'preview',now=self.now)
    def test_signed_wrong_identity_time_version_sequence_or_url_is_rejected(self):
        cases=[{'schema':True},{'product':'other'},{'architecture':'x86_64'},{'kind':'command'},{'channel':'stable'},{'sequence':True},{'sequence':0},{'version':'../../bad'},{'archive_sha256':'bad'},{'key_id':'0'*64},{'bundle_url':'http://updates.invalid/x'},{'bundle_url':'https://user:secret@updates.invalid/x'},{'issued_at':True},{'issued_at':self.now+301},{'expires_at':self.now},{'expires_at':self.now+index.MAX_VALIDITY+1},{'extra':'command'}]
        for change in cases:
            with self.subTest(change=change),self.assertRaises(ValueError):index.verify_index(self.signed({**self.meta,**change}),self.public.read_bytes(),'preview',now=self.now)
    def test_signed_index_cannot_recede_or_rebind_a_seen_sequence(self):
        result,download=self.fetch();self.assertTrue(result['ok']);download.assert_called_once()
        path=self.root/'var/lib/dmr-updates/index-preview.json';before=path.read_bytes()
        for change in ({'sequence':16},{'archive_sha256':'0'*64},{'version':'0.1.0-other'}):
            with patch.object(index,'download_index',return_value=self.signed({**self.meta,**change})),patch.object(bundles,'download_and_stage') as download:
                with self.assertRaises(ValueError):channel.fetch_channel(self.root)
                download.assert_not_called();self.assertEqual(path.read_bytes(),before)
        renewed={**self.meta,'issued_at':self.now+1,'expires_at':self.now+31*24*3600}
        result,_=self.fetch(self.signed(renewed));self.assertTrue(result['ok'])
    def test_invalid_index_never_becomes_a_bundle_network_request(self):
        for raw in (b'{}',self.signed({**self.meta,'expires_at':self.now-1})):
            with patch.object(index,'download_index',return_value=raw),patch.object(bundles,'download_and_stage') as download:
                with self.assertRaises(ValueError):channel.fetch_channel(self.root)
                download.assert_not_called()
        self.assertEqual(json.loads((self.root/'var/lib/dmr-updates/fetch-result.json').read_text()),{'schema':1,'ok':False})
    def test_corrupt_sequence_state_or_symlink_fails_closed(self):
        self.fetch();path=self.root/'var/lib/dmr-updates/index-preview.json'
        for state in ({'schema':1,'PRIVATE':'SYNTHETIC-PRIVATE'}, {'schema':1,'key_id':self.meta['key_id'],'sequence':False,'version':self.version,'archive_sha256':self.meta['archive_sha256']}):
            path.write_text(json.dumps(state))
            with patch.object(index,'download_index',return_value=self.raw),patch.object(bundles,'download_and_stage') as download:
                with self.assertRaises(ValueError):channel.fetch_channel(self.root)
                download.assert_not_called()
        path.unlink();path.symlink_to(self.package)
        with patch.object(index,'download_index',return_value=self.raw),self.assertRaises(ValueError):channel.fetch_channel(self.root)
    def test_mutually_exclusive_channel_modes_and_missing_trust_prevent_index_request(self):
        value=json.loads(self.config.read_text());value['bundle_url']='https://updates.invalid/x';self.config.write_text(json.dumps(value))
        with patch.object(index,'download_index') as download:
            with self.assertRaises(ValueError):channel.fetch_channel(self.root)
            download.assert_not_called()
        del value['bundle_url'];self.config.write_text(json.dumps(value));(self.trust/'release-ed25519.der').unlink()
        with patch.object(index,'download_index') as download:
            with self.assertRaises(OSError):channel.fetch_channel(self.root)
            download.assert_not_called()
    def test_real_https_index_then_bundle_and_current_index_skips_zip(self):
        self.https_flow(None)
    def test_real_https_digest_mismatch_refuses_before_staging(self):
        self.https_flow('hash')
    def test_real_https_version_mismatch_refuses_before_staging(self):
        self.https_flow('version')
    def test_real_https_sequence_mismatch_refuses_before_staging(self):
        self.https_flow('sequence')
    def https_flow(self,mismatch):
        hits=[];plain_hits=[];body=b'';package=self.package.read_bytes()
        class Plain(BaseHTTPRequestHandler):
            def do_GET(s):plain_hits.append(s.path);s.send_response(200);s.end_headers()
            def log_message(self,*args):pass
        plain=ThreadingHTTPServer(('127.0.0.1',0),Plain)
        class Secure(BaseHTTPRequestHandler):
            def do_GET(s):
                hits.append(s.path)
                if s.path=='/redirect':s.send_response(302);s.send_header('Location','http://127.0.0.1:'+str(plain.server_port)+'/downgrade');s.end_headers();return
                payload=package if s.path=='/package' else body
                s.send_response(200);s.send_header('Content-Length',str(index.MAX_INDEX+1 if s.path=='/huge' else len(payload)+1 if s.path=='/truncated' else len(payload)));s.end_headers()
                if s.path!='/huge':s.wfile.write(payload)
            def log_message(self,*args):pass
        secure=ThreadingHTTPServer(('127.0.0.1',0),Secure)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(str(Path(self.keys.name)/'tls.crt'),str(Path(self.keys.name)/'tls.pem'));secure.socket=tls.wrap_socket(secure.socket,server_side=True)
        threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (plain,secure)]
        for t in threads:t.start()
        origin='https://localhost:'+str(secure.server_port)
        metadata={**self.meta,'bundle_url':origin+'/package'}
        if mismatch=='hash':metadata['archive_sha256']='0'*64
        if mismatch=='version':metadata['version']='0.1.0-wrong'
        if mismatch=='sequence':metadata['sequence']=18
        body=self.signed(metadata)
        config=json.loads(self.config.read_text());config['index_url']=origin+'/index';self.config.write_text(json.dumps(config))
        context=ssl.create_default_context(cafile=str(Path(self.keys.name)/'tls.crt'))
        try:
            with patch.object(index.ssl,'create_default_context',return_value=context):
                if mismatch:
                    with self.assertRaises(ValueError):channel.fetch_channel(self.root)
                    staging=self.root/'var/lib/dmr-updates/staging';self.assertFalse(staging.exists() and any(staging.iterdir()))
                else:
                    result=channel.fetch_channel(self.root);self.assertTrue(result['ok']);self.assertEqual(hits,['/index','/package'])
                    before=set((self.root/'var/lib/dmr-updates/staging').iterdir());state=self.root/'var/lib/dmr-updates/state.json';state.write_text(json.dumps({'schema':1,'highest_sequence':17}))
                    self.assertTrue(channel.fetch_channel(self.root)['no_update']);self.assertEqual(hits,['/index','/package','/index']);self.assertEqual(set((self.root/'var/lib/dmr-updates/staging').iterdir()),before)
                for suffix in ('/huge','/truncated','/redirect'):
                    with self.assertRaises(ValueError):index.download_index(origin+suffix)
            self.assertFalse(plain_hits)
            self.assertEqual((self.root/'etc/mmdvm-dmr/settings.json').read_text(),'LOCAL-BM-SECRET')
        finally:
            for s in (plain,secure):s.shutdown();s.server_close()
            for t in threads:t.join(timeout=2)
