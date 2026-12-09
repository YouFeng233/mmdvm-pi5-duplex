import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io
import threading
import unittest
from unittest.mock import patch
from dmr_dashboard import monitor_proxy

class Request:
    def __init__(self,path='/monitor/api/v1/info?detail=1'):
        self.path=path;self.wfile=io.BytesIO();self.headers={};self.status=None;self.close_connection=False
    def cookie_token(self):return 'SYNTHETIC_DMR_SESSION'
    def send_response(self,value):self.status=value
    def send_header(self,name,value):self.headers[name]=value
    def end_headers(self):pass
    def json_response(self,value,status):self.status=status
class Session:
    def session(self,token):return {'name':'SYNTHETIC_ADMIN'}

class MonitorTests(unittest.TestCase):
    def test_unauthenticated_request_never_reaches_netdata(self):
        request=Request()
        with patch.object(monitor_proxy.http.client,'HTTPConnection') as connect:
            monitor_proxy.serve(request,None);connect.assert_not_called()
        self.assertEqual(request.status,302);self.assertEqual(request.headers['Location'],'/settings')
    def test_authenticated_entry_skips_vendor_sign_in_console(self):
        request=Request('/monitor/')
        with patch.object(monitor_proxy.http.client,'HTTPConnection') as connect:
            monitor_proxy.serve(request,Session());connect.assert_not_called()
        self.assertEqual(request.status,302);self.assertEqual(request.headers['Location'],'/monitor/v3/')
    def test_actual_loopback_forwarding_preserves_query_and_does_not_send_admin_secrets(self):
        observed={}
        class Backend(BaseHTTPRequestHandler):
            def do_GET(self):
                observed.update(path=self.path,cookie=self.headers.get('Cookie'),authorization=self.headers.get('Authorization'))
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length','2');self.end_headers();self.wfile.write(b'{}')
            def log_message(self,*args):pass
        backend=ThreadingHTTPServer(('127.0.0.1',0),Backend);thread=threading.Thread(target=backend.serve_forever);thread.start()
        connection=http.client.HTTPConnection
        def connect(host,port,**kwargs):
            self.assertEqual((host,port),('127.0.0.1',19999));return connection('127.0.0.1',backend.server_port,**kwargs)
        try:
            request=Request()
            with patch.object(monitor_proxy.http.client,'HTTPConnection',side_effect=connect):monitor_proxy.serve(request,Session())
            self.assertEqual(request.status,200);self.assertEqual(request.wfile.getvalue(),b'{}')
            self.assertEqual(observed,{'path':'/api/v1/info?detail=1','cookie':None,'authorization':None})
            self.assertEqual(request.headers['Cache-Control'],'no-store')
        finally:backend.shutdown();thread.join();backend.server_close()
    def test_only_content_addressed_root_fonts_are_monitoring_assets(self):
        for path in ('/24bc59b4b4ad02d1666d.woff2','/d73e2e25bcd162ae992f.woff'):
            self.assertTrue(monitor_proxy.handles(path))
        for path in ('/fonts/Inconsolata.ttf','/api/session','/admin.woff2',
                     '//example.com/a.woff2','/24bc59b4b4ad02d1666d.woff2/../api'):
            self.assertFalse(monitor_proxy.handles(path))
    def test_root_font_is_authenticated_and_forwarded_without_prefix_removal(self):
        path='/24bc59b4b4ad02d1666d.woff2'
        request=Request(path)
        with patch.object(monitor_proxy.http.client,'HTTPConnection') as connect:
            monitor_proxy.serve(request,None);connect.assert_not_called()
        self.assertEqual(request.status,302)
        request=Request(path)
        with patch.object(monitor_proxy.http.client,'HTTPConnection') as connect:
            response=connect.return_value.getresponse.return_value
            response.status=200;response.getheader.return_value=None
            response.read.side_effect=[b'SYNTHETIC_FONT',b'']
            monitor_proxy.serve(request,Session())
            connect.assert_called_once_with('127.0.0.1',19999,timeout=10)
            connect.return_value.request.assert_called_once_with('GET','/v3'+path,headers={'Accept-Encoding':'identity'})
        self.assertEqual(request.wfile.getvalue(),b'SYNTHETIC_FONT')

    def test_absent_agent_is_reported_without_internal_details(self):
        request=Request()
        with patch.object(monitor_proxy.http.client,'HTTPConnection') as connect:
            connect.return_value.request.side_effect=OSError('SYNTHETIC INTERNAL ERROR')
            monitor_proxy.serve(request,Session())
        self.assertEqual(request.status,503)

if __name__=='__main__':unittest.main()
