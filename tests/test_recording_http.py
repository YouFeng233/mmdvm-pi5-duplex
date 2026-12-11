import http.client
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from dmr_dashboard.auth import Auth
from dmr_dashboard.server import handler
from dmr_dashboard.state import State
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.recording_store import RecordingStore
from dmr_dashboard.recording_rpc import Server,request
from test_recording_dmr import packet

class RecordingHTTPTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name)
        self.store=RecordingStore(root/'recordings',root/'writes.lock',wall=lambda:1700000000)
        for slot in (1,2):
            h=self.store.start(parse(packet(slot=slot,target=9+slot)),'RF' if slot==1 else 'NET',0)
            self.store.write(h,b'\x01\x00'*480);self.store.finish(h,{'ended_reason':'ptt_release'})
        self.identifier=self.store.listing()['items'][0]['id']
        self.rpc_path=root/'service.sock'
        self.rpc=Server(self.rpc_path,self.store,{os.geteuid()})
        self.rpc_thread=threading.Thread(target=self.rpc.serve_forever,daemon=True);self.rpc_thread.start()
        self.reader=lambda operation,filters=None:request(operation,filters,socket_path=self.rpc_path,expected_uid=os.geteuid())
        self.state=State(root/'calls.sqlite');self.auth=Auth(root/'auth.sqlite')
        self.auth.bootstrap('synthetic-admin','SyntheticTestOnly-829')
        token,_=self.auth.login('synthetic-admin','SyntheticTestOnly-829','127.0.0.1')
        self.cookie='dmr_session='+token
        self.http=ThreadingHTTPServer(('127.0.0.1',0),handler(self.state,self.auth,recordings=self.reader))
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.http.shutdown();self.http.server_close();self.thread.join()
        self.rpc.shutdown();self.rpc.server_close();self.rpc_thread.join()
        self.store.close();self.state.close();self.auth.db.close();self.temp.cleanup()
    def get(self,path,headers=None,authenticated=True,method='GET'):
        connection=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=5)
        values={'Cookie':self.cookie} if authenticated else {}
        values.update(headers or {})
        connection.request(method,path,headers=values);response=connection.getresponse()
        status=response.status;head=dict(response.getheaders());body=response.read();connection.close()
        return status,head,body
    def test_authenticated_list_enriches_contacts_without_changing_recordings(self):
        before=self.store.listing()['items']
        self.state.identities={'1000001':{'callsign':'TEST1','name':'Synthetic Name','alias':'Desk Alias'}}
        status,_,body=self.get('/api/recordings')
        items=json.loads(body)['items']
        self.assertEqual(status,200)
        self.assertTrue(all((x['source_callsign'],x['source_name'],x['source_alias'],x['source_id'])==
                            ('TEST1','Synthetic Name','Desk Alias',1000001) for x in items))
        self.assertEqual(self.store.listing()['items'],before)
        self.state.identities['1000001']={'callsign':'TEST2','name':'Updated Name'}
        items=json.loads(self.get('/api/recordings')[2])['items']
        self.assertTrue(all(x['source_callsign']=='TEST2' and x['source_alias']=='Updated Name' for x in items))

    def test_contacts_missing_offline_and_untrusted_text_do_not_break_replay(self):
        self.state.identities={'1000001':{'callsign':'<img src=x onerror=alert(1)>','name':'x'*200}}
        item=json.loads(self.get('/api/recordings')[2])['items'][0]
        self.assertEqual(item['source_callsign'],'<img src=x onerror=alert(1)>')
        self.assertEqual(len(item['source_alias']),100)
        class Offline:
            def get_many(self,ids):raise OSError('synthetic offline contacts')
        self.state.identities=Offline()
        item=json.loads(self.get('/api/recordings')[2])['items'][0]
        self.assertEqual((item['source_callsign'],item['source_alias'],item['source_id']),('','',1000001))
        self.assertEqual(self.get('/api/recordings/'+self.identifier+'/audio.wav')[0],200)

    def test_anonymous_requests_never_query_contacts(self):
        class NoQuery:
            def get_many(self,ids):raise AssertionError('Unauthenticated lookup')
        self.state.identities=NoQuery()
        self.assertEqual(self.get('/api/recordings',authenticated=False)[0],401)

    def test_original_admin_auth_gates_list_status_and_audio(self):
        for path in ('/api/recordings','/api/recordings/status','/api/recordings/'+self.identifier+'/audio.wav'):
            self.assertEqual(self.get(path,authenticated=False)[0],401)
        self.assertEqual(self.get('/recordings')[0],200)
    def test_real_rpc_fd_full_wav_and_browser_ranges(self):
        path='/api/recordings/'+self.identifier+'/audio.wav'
        status,headers,full=self.get(path)
        self.assertEqual((status,len(full),full[:4]),(200,1004,b'RIFF'))
        self.assertEqual(headers['Content-Type'],'audio/wav')
        self.assertEqual(headers['Cache-Control'],'no-store')
        for value,start,end in [('bytes=0-43',0,43),('bytes=44-',44,1003),('bytes=-10',994,1003),('bytes=0-999999',0,1003)]:
            status,headers,data=self.get(path,{'Range':value})
            self.assertEqual((status,data),(206,full[start:end+1]))
            self.assertEqual(headers['Content-Range'],f'bytes {start}-{end}/1004')
        status,headers,data=self.get(path,{'Range':'bytes=0-43'},method='HEAD')
        self.assertEqual((status,headers['Content-Length'],data),(206,'44',b''))
    def test_unsatisfiable_or_multiple_ranges_rejected(self):
        path='/api/recordings/'+self.identifier+'/audio.wav'
        for value in ('bytes=1004-','bytes=5-4','bytes=-0','bytes=0-1,4-5','items=0-1'):
            status,headers,body=self.get(path,{'Range':value})
            self.assertEqual((status,body),(416,b''))
            self.assertEqual(headers['Content-Range'],'bytes */1004')
    def test_time_slot_target_filters_and_invalid_queries(self):
        status,_,body=self.get('/api/recordings?slot=2&tg=11&from=1699999999&to=1700000001')
        items=json.loads(body)['items']
        self.assertEqual(status,200);self.assertEqual(len(items),1)
        self.assertEqual((items[0]['slot'],items[0]['target_id']),(2,11))
        for query in ('slot=3','slot=1&slot=2','limit=101','from=nan','tg=0','path=/etc/shadow','cursor=%7B%7D'):
            self.assertEqual(self.get('/api/recordings?'+query)[0],400)
    def test_missing_audio_and_path_traversal_never_returns_file(self):
        for path in ('/api/recordings/../../etc/shadow','/api/recordings/'+'0'*32+'/audio.wav',
                     '/api/recordings/%2e%2e/audio.wav'):
            self.assertEqual(self.get(path)[0],404)
    def test_status_and_component_offline_do_not_break_dashboard(self):
        status,_,body=self.get('/api/recordings/status')
        self.assertEqual((status,json.loads(body)['recordings']),(200,2))
        self.rpc.shutdown();self.rpc.server_close();self.rpc_thread.join()
        self.assertEqual(self.get('/api/recordings/status')[0],503)
        self.rpc_path.unlink() # Production daemon removes its socket on stop.
        for path in ('/api/recordings','/api/recordings/status','/api/recordings/'+self.identifier+'/audio.wav'):
            self.assertEqual(self.get(path)[0],503)
        self.assertEqual(self.get('/api/health')[0],200)
        self.assertEqual(self.get('/api/state')[0],200)
    def test_rpc_rejects_wrong_peer_identity_and_non_read_operation(self):
        with self.assertRaises(ValueError):request('status',socket_path=self.rpc_path,expected_uid=os.geteuid()+1)
        with self.assertRaises(ValueError):request('delete',socket_path=self.rpc_path,expected_uid=os.geteuid())
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.connect(str(self.rpc_path));client.sendall(b'{"operation":"status","filters":{},"command":"reboot"}\n')
            self.assertEqual(json.loads(client.recv(1024)),{'ok':False,'error':'invalid'})
