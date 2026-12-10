import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from dmr_dashboard.auth import Auth
from dmr_dashboard.server import handler
from dmr_dashboard.state import State
from dmr_dashboard.control import Controller

class RecordingAdminHTTPTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name)
        self.auth=Auth(root/'auth.sqlite');self.state=State(root/'calls.sqlite')
        self.auth.bootstrap('synthetic-admin','SyntheticTestOnly-829')
        token,self.csrf=self.auth.login('synthetic-admin','SyntheticTestOnly-829','127.0.0.1')
        self.cookie='dmr_session='+token;self.commands=[]
        def controller(operation,settings=None):
            self.commands.append((operation,settings))
            if operation=='public_preferences':return {'ui_language':'zh-CN'}
            if operation=='recording_status':return {'ok':True,'installed':False,'configuration':{}}
            if operation=='recording_apply':return {'ok':True,'ready':True,'radio_restarted':False}
            raise ValueError('unsupported synthetic operation')
        self.http=ThreadingHTTPServer(('127.0.0.1',0),handler(self.state,self.auth,controller=controller))
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
        self.origin='http://127.0.0.1:'+str(self.http.server_port)
    def tearDown(self):
        self.http.shutdown();self.http.server_close();self.thread.join()
        self.auth.db.close();self.state.close();self.temp.cleanup()
    def request(self,method,path,body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=5)
        values={'Content-Type':'application/json','Origin':self.origin}
        values.update(headers or {})
        c.request(method,path,body=None if body is None else json.dumps(body),headers=values)
        r=c.getresponse();data=r.read();result=(r.status,data);c.close();return result
    def test_configuration_read_and_write_require_original_administrator(self):
        self.assertEqual(self.request('GET','/api/recording/settings')[0],401)
        self.assertEqual(self.request('POST','/api/recording/settings',{})[0],401)
        self.assertEqual(self.request('POST','/api/recording/settings',{}, {'Cookie':self.cookie})[0],403)
        self.assertEqual(self.request('POST','/api/recording/settings',{}, {'Cookie':self.cookie,'X-DMR-CSRF':self.csrf,'Origin':'https://foreign.invalid'})[0],403)
        self.assertNotIn('recording_apply',[x[0] for x in self.commands])
        self.assertEqual(self.request('POST','/api/recording/settings',{'enabled':False}, {'Cookie':self.cookie,'X-DMR-CSRF':self.csrf})[0],200)
        self.assertEqual(self.commands[-1],('recording_apply',{'enabled':False}))
    def test_separate_page_and_status_have_correct_access(self):
        self.assertEqual(self.request('GET','/settings/recording')[0],200)
        self.assertEqual(self.request('GET','/api/recording/settings',headers={'Cookie':self.cookie})[0],200)
    def test_preview_controller_reports_uninstalled_without_native_operations(self):
        root=Path(self.temp.name)/'preview/etc/mmdvm-dmr'
        result=Controller(root,dry_run=True).execute({'operation':'recording_status'})
        self.assertFalse(result['installed'])
        self.assertFalse(result['configuration']['enabled'])
