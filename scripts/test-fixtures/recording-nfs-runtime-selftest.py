"""Real two-slot UDP tap, decoder, app Runtime, NFS and authenticated HTTP."""
import copy,hashlib,http.client,json,os,signal,socket,threading,time
from pathlib import Path
from http.server import ThreadingHTTPServer
from dmr_dashboard.auth import Auth
from dmr_dashboard.state import State
from dmr_dashboard.server import handler
from dmr_dashboard.recording_audio import Decoder
from dmr_dashboard.recording_capture import Capture
from dmr_dashboard.recording_catalog import Catalog
from dmr_dashboard.recording_config import DEFAULTS
from dmr_dashboard.recording_service import Runtime
from dmr_dashboard.recording_rpc import Server,request
from test_recording_dmr import packet,FIXTURES

def run(root,client,export,server,decoder,require,wait):
    runtime=None;catalog=None;rpc=None;web=None;state=None;auth=None;paused=False
    host=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);gateway=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    host.bind(('127.0.0.1',0));gateway.bind(('127.0.0.1',0));host.settimeout(2);gateway.settimeout(2)
    config=copy.deepcopy(DEFAULTS)
    config.update(enabled=True,retention_days=0,limit_bytes=64_000_000,min_free_bytes=16*1024**2,
                  channels=[{'slot':1,'target':9,'private':False,'direction':'RF'},
                            {'slot':2,'target':9,'private':False,'direction':'NET'}],
                  nfs_enabled=True,nfs_directory=str(client),nfs_source='127.0.0.1:/dmr')
    frames=(decoder.parent/'synthetic-voice.ambe').read_bytes()
    try:
        catalog=Catalog(config,root=root/'full-runtime',wall=lambda:1700000300)
        runtime=Runtime(catalog,capture_factory=lambda:Capture(host.getsockname()[1],gateway.getsockname()[1]),
                        decoder_factory=lambda:Decoder(decoder))
        def wait_runtime(predicate,seconds):
            try:wait(predicate,seconds)
            except RuntimeError:
                print('DMR_NFS_RUNTIME_DIAGNOSTIC='+json.dumps({'status':runtime.status(),'calls':runtime.listing()['items']}),flush=True)
                raise
        runtime.start();wait_runtime(lambda:runtime.status()['ready'],8)
        state=State(root/'runtime-web-state.sqlite');auth=Auth(root/'runtime-auth.sqlite')
        auth.bootstrap('synthetic_runtime','Synthetic-runtime-only-password')
        token,_=auth.login('synthetic_runtime','Synthetic-runtime-only-password','127.0.0.1')
        rpc_path=root/'runtime-recordings.sock';rpc=Server(rpc_path,runtime,{os.geteuid()})
        rpc_thread=threading.Thread(target=rpc.serve_forever,daemon=True);rpc_thread.start()
        read=lambda op,filters=None:request(op,filters,socket_path=rpc_path,expected_uid=os.geteuid())
        web=ThreadingHTTPServer(('127.0.0.1',0),handler(state,auth,recordings=read))
        web_thread=threading.Thread(target=web.serve_forever,daemon=True);web_thread.start()
        def get(path,headers=None):
            c=http.client.HTTPConnection('127.0.0.1',web.server_port,timeout=3)
            try:
                c.request('GET',path,headers={'Cookie':'dmr_session='+token,**(headers or {})})
                response=c.getresponse();return response.status,response.read(50000)
            finally:c.close()
        received=[0];streams=[0]
        def send(data,direction):
            source,target,port=(host,gateway,gateway.getsockname()[1]) if direction=='RF' else (gateway,host,host.getsockname()[1])
            source.sendto(data,('127.0.0.1',port))
            if target.recv(128)!=data:raise RuntimeError('Unchanged forwarding fixture packet mismatch')
            received[0]+=1
        def emit():
            streams[0]+=1;stream=streams[0]
            for slot,direction in ((1,'RF'),(2,'NET')):send(packet('header',slot=slot,seq=0,stream=stream),direction)
            for n in range(40):
                bits=''.join(format(x,'08b') for x in frames[n*27:n*27+27])
                burst=bytearray(int(bits[:108]+'0'*48+bits[108:],2).to_bytes(33,'big'))
                emb=bytes.fromhex(FIXTURES['emb']['16'])
                for index,mask in ((13,15),(14,240),(18,15),(19,240)):burst[index]=(burst[index]&~mask)|(emb[index]&mask)
                for slot,direction in ((1,'RF'),(2,'NET')):
                    data=bytearray(packet(slot=slot,seq=n+1,stream=stream));data[20:53]=burst;send(bytes(data),direction)
                time.sleep(.003)
            for slot,direction in ((1,'RF'),(2,'NET')):send(packet('end',slot=slot,seq=41,stream=stream),direction)
        emit()
        wait_runtime(lambda:runtime.status()['recordings']==2 and runtime.status()['pending_archive']==0 and runtime.status()['archive_worker']['completed']==2,15)
        items=runtime.listing()['items']
        require('full_runtime_two_slots_decode_and_archive_once',len(items)==2 and {(i['slot'],i['direction'],i['audio_seconds'],i['archive']) for i in items}=={(1,'RF',2.4,'archived'),(2,'NET',2.4,'archived')})
        status,data=get('/api/recordings?limit=50')
        require('full_runtime_authenticated_web_lists_archived_calls',status==200 and len(json.loads(data)['items'])==2)
        os.kill(server.pid,signal.SIGSTOP);paused=True;emit()
        wait_runtime(lambda:runtime.status()['recordings']==4 and runtime.status()['archive_worker']['busy'],10)
        require('full_runtime_nas_outage_keeps_capture_and_writer_ready',runtime.status()['ready'] and runtime.status()['capture_ready'])
        require('full_runtime_nas_write_marks_busy_for_power_guard',runtime.status()['busy_io'])
        recent=next(i for i in runtime.listing()['items'] if i['archive']=='pending')
        fd,size=runtime.open_audio(recent['id'])
        try:local=os.pread(fd,size,0)
        finally:os.close(fd)
        status,data=get('/api/recordings/'+recent['id']+'/audio.wav')
        require('full_runtime_local_http_playback_during_nfs_outage',status==200 and data==local and len(data)==38444)
        status,data=get('/api/recordings/'+recent['id']+'/audio.wav',{'Range':'bytes=44-363'})
        require('full_runtime_range_playback_during_nfs_outage',status==206 and data==local[44:364])
        require('full_runtime_web_health_survives_nfs_outage',get('/api/health')[0]==200)
        os.kill(server.pid,signal.SIGCONT);paused=False
        wait_runtime(lambda:runtime.status()['pending_archive']==0 and runtime.status()['archive_worker']['completed']==4,15)
        require('full_runtime_restored_nfs_automatically_backfills_both_slots',all(i['archive']=='archived' for i in runtime.listing()['items']))
        for _,store in catalog.stores:
            with store.mutex:rows=store.db.execute('SELECT metadata FROM recordings').fetchall()
            for row in rows:
                m=json.loads(row[0]);base=export/'2023-11-14'/(store.owner+'-'+m['id'])
                if hashlib.sha256(base.with_suffix('.wav').read_bytes()).hexdigest()!=m['wav_sha256']:
                    raise RuntimeError('Runtime archived WAV hash mismatch')
        require('full_runtime_all_four_remote_wav_hashes_match',True)
        require('full_runtime_udp_peers_receive_all_168_unchanged_packets',received[0]==168)
        require('full_runtime_capture_queue_reports_zero_fixture_drops',runtime.status()['application_queue_drops']==0)
        # This concerns the synthetic recording tap only, never physical RF.
    finally:
        if paused:os.kill(server.pid,signal.SIGCONT)
        if web:web.shutdown();web.server_close();web_thread.join(timeout=3)
        if rpc:rpc.shutdown();rpc.server_close();rpc_thread.join(timeout=3)
        if runtime:runtime.close()
        elif catalog:catalog.close()
        if auth:auth.db.close()
        if state:state.close()
        host.close();gateway.close()
