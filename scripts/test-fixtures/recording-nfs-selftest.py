#!/usr/bin/env python3
"""Actual kernel NFSv4 test: fresh export and explicit isolated opt-in only."""
import fcntl,hashlib,http.client,json,os,platform,select,signal,socket,subprocess,sys,tempfile,threading,time,uuid,wave
from pathlib import Path
from http.server import ThreadingHTTPServer
from dmr_dashboard.auth import Auth
from dmr_dashboard.state import State
from dmr_dashboard.server import handler
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.recording_store import RecordingStore,_json
from dmr_dashboard.recording_archive import ArchiveQueue
from dmr_dashboard.recording_rpc import Server,request
from test_recording_dmr import packet
CHECKS={};LAST_CHILD={}
def require(name,value):
    CHECKS[name]=bool(value)
    if not value:raise RuntimeError(name)
def wait(predicate,seconds=8):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.03)
    raise RuntimeError('Known fixture condition timed out')
def main():
    require('explicit_isolated_container',os.environ.get('DMR_RECORDING_NFS_TEST')=='isolated' and os.geteuid()==0 and set(os.listdir('/sys/class/net'))=={'lo'})
    export=Path('/exports')
    require('fresh_dedicated_export_volume',os.path.ismount(export) and not list(export.iterdir()))
    os.chown(export,65534,65534);os.chmod(export,0o700)
    Path('/run/ganesha').mkdir(exist_ok=True)
    client=Path('/mnt/dmr-nfs-selftest');client.mkdir()
    log=Path('/tmp/dmr-nfs-selftest-server.log').open('wb')
    rpc=subprocess.Popen(['/usr/sbin/rpcbind','-f','-w'],stdout=log,stderr=subprocess.STDOUT)
    time.sleep(.3)
    server=subprocess.Popen(['/usr/bin/ganesha.nfsd','-F','-f',str(Path(__file__).with_name('recording-nfs.conf')),'-L','STDERR'],stdout=log,stderr=subprocess.STDOUT)
    mounted=False;stopped=False;jobs=[];http_server=None;rpc_server=None;store=None;auth=None;state=None
    temporary=tempfile.TemporaryDirectory(prefix='dmr-real-nfs-');root=Path(temporary.name)
    try:
        def listening():
            if server.poll() is not None:raise RuntimeError('NFS server exited')
            try:
                with socket.create_connection(('127.0.0.1',2049),timeout=.2):return True
            except OSError:return False
        wait(listening)
        def mount():
            subprocess.run(['mount','-t','nfs','-o','vers=4.1,proto=tcp,port=2049,hard,timeo=10,retrans=1,retry=0','127.0.0.1:/dmr',str(client)],check=True,capture_output=True,timeout=15)
        mount();mounted=True
        require('real_kernel_nfs4_mount',subprocess.check_output(['findmnt','-n','-T',str(client),'-o','FSTYPE'],text=True).strip()=='nfs4')
        fixture=Path('/fixtures/synthetic-voice.wav')
        if not fixture.is_file():
            fixture=root/'decoder/synthetic-voice.wav'
            subprocess.run([sys.executable,'-B',str(Path(__file__).resolve().parents[1]/'generate-recording-test-audio.py'),'--output',str(fixture.parent)],
                           check=True,timeout=120)
        with wave.open(str(fixture),'rb') as w:
            require('synthetic_pcm_only',(w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes())==(1,2,8000,19200));pcm=w.readframes(19200)
        store=RecordingStore(root/'recordings',root/'writes.lock',wall=lambda:1700000000,archive_required=True)
        def record():
            h=store.start(parse(packet()),'RF',time.monotonic());store.write(h,pcm);store.finish(h,{'ended_reason':'ptt_release'});return h['id']
        def value(identifier):
            meta=json.loads(store.db.execute('SELECT metadata FROM recordings WHERE id=?',(identifier,)).fetchone()[0])
            return {'format':1,'owner':store.owner,'id':identifier,'attempt':uuid.uuid4().hex,'destination':str(client),'mount_source':'127.0.0.1:/dmr','metadata':meta,'metadata_sha256':hashlib.sha256(_json(meta)).hexdigest()}
        lease_path=root/'archive.lock'
        wrapper=root/'pinned-worker.py'
        wrapper.write_text("""import os,sys
from dmr_dashboard import recording_nfs as module
progress,gate=map(int,sys.argv[1:3]);sys.argv=['recording_nfs',*sys.argv[3:]]
original=module._nfs_fd
first=True
def verified(fd,expected):
 global first
 original(fd,expected)
 if first:
  first=False;os.write(progress,b'1');os.close(progress)
  if os.read(gate,1)!=b'1':raise ValueError('Fixture gate closed')
  os.close(gate)
module._nfs_fd=verified
module.main()
""")
        def start(payload,uid=None,pause=False,source_store=None,lifecycle=None):
            source_store=source_store or store
            audio,_=source_store.open_audio(payload['id'])
            if uid is not None:
                path=root/('role-audio-'+uuid.uuid4().hex)
                with path.open('xb') as f:f.write(os.pread(audio,payload['metadata']['wav_bytes'],0))
                path.chmod(0o600);os.chown(path,uid,uid);os.close(audio);audio=os.open(path,os.O_RDONLY)
            body=os.memfd_create('dmr-nfs-request',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
            os.fchmod(body,0o600);os.write(body,json.dumps(payload,allow_nan=False).encode())
            fcntl.fcntl(body,fcntl.F_ADD_SEALS,fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL)
            if lifecycle is None:
                guard=os.open(source_store.write_lock,os.O_RDONLY|os.O_NOFOLLOW);fcntl.flock(guard,fcntl.LOCK_SH|fcntl.LOCK_NB)
                lease=os.open(lease_path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600);fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
            else:guard,lease=map(os.dup,lifecycle)
            args=[sys.executable,'-B','-m','dmr_dashboard.recording_nfs','--request-fd',str(body),'--audio-fd',str(audio),'--guard-fd',str(guard),'--lease-fd',str(lease)]
            extra=()
            if pause:
                progress_read,progress_write=os.pipe();gate_read,gate_write=os.pipe()
                args=[sys.executable,'-B',str(wrapper),str(progress_write),str(gate_read),*args[4:]]
                extra=(progress_write,gate_read)
            if uid is not None:args=['setpriv','--reuid='+str(uid),'--regid='+str(uid),'--clear-groups','--inh-caps=-all','--ambient-caps=-all',*args]
            try:
                job=subprocess.Popen(args,pass_fds=(body,audio,guard,lease,*extra),close_fds=True,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE);jobs.append(job)
                job.fixture_gate=gate_write if pause else None;job.fixture_progress=progress_read if pause else None
            finally:
                for fd in (body,audio,guard,lease,*extra):os.close(fd)
            return job
        def finish(job):
            output,error=job.communicate(timeout=25)
            if job.returncode:raise RuntimeError('Copy child failed: '+error.decode(errors='replace')[-1000:])
            result=json.loads(output);LAST_CHILD.clear();LAST_CHILD.update(result);return result
        first=record();payload=value(first);online=finish(start(payload))
        require('completed_wav_json_copy',online.get('ok') is True)
        date,base=online['relative'].split('/');wav=export/date/(base+'.wav');meta=export/date/(base+'.json')
        require('remote_pair_hashes_match',hashlib.sha256(wav.read_bytes()).hexdigest()==payload['metadata']['wav_sha256'] and hashlib.sha256(meta.read_bytes()).hexdigest()==payload['metadata_sha256'])
        before={p.name for p in (export/date).iterdir()};again=finish(start(value(first)))
        require('retry_is_idempotent_without_duplicates',again.get('ok') is True and again['relative']==online['relative'] and before=={p.name for p in (export/date).iterdir()})
        second=record();mapped=finish(start(value(second),uid=60001))
        require('nonroot_all_squash_uid_mapping_supported',mapped.get('ok') is True)
        partial=record();partial_value=value(partial)
        partial_wav=client/date/(store.owner+'-'+partial+'.wav')
        fd,_=store.open_audio(partial)
        try:
            with partial_wav.open('xb') as output:
                output.write(os.pread(fd,partial_value['metadata']['wav_bytes'],0));output.flush();os.fsync(output.fileno())
        finally:os.close(fd)
        identity=partial_wav.stat().st_ino
        repaired=finish(start(partial_value))
        require('wav_only_commit_resumes_without_rewriting_wav',repaired.get('ok') is True and partial_wav.stat().st_ino==identity)
        state=State(root/'calls.sqlite');auth=Auth(root/'auth.sqlite');auth.bootstrap('synthetic_nfs','Synthetic-NFS-only-password')
        token,_=auth.login('synthetic_nfs','Synthetic-NFS-only-password','127.0.0.1')
        rpc_path=root/'recording.sock';rpc_server=Server(rpc_path,store,{os.geteuid()})
        rpc_thread=threading.Thread(target=rpc_server.serve_forever,daemon=True);rpc_thread.start()
        reader=lambda op,filters=None:request(op,filters,socket_path=rpc_path,expected_uid=os.geteuid())
        http_server=ThreadingHTTPServer(('127.0.0.1',0),handler(state,auth,recordings=reader))
        http_thread=threading.Thread(target=http_server.serve_forever,daemon=True);http_thread.start()
        def get(path):
            c=http.client.HTTPConnection('127.0.0.1',http_server.server_port,timeout=3)
            try:
                c.request('GET',path,headers={'Cookie':'dmr_session='+token});r=c.getresponse();return r.status,r.read(50000)
            finally:c.close()
        blocked_id=record();os.kill(server.pid,signal.SIGSTOP);stopped=True
        blocked=start(value(blocked_id));time.sleep(.8)
        require('hard_nfs_copy_waits_in_separate_child',blocked.poll() is None)
        targets=[os.readlink(p) for p in Path('/proc/'+str(blocked.pid)+'/fd').iterdir()]
        require('child_has_no_database_or_instance_lock',not any('index.sqlite' in p or '.instance.lock' in p for p in targets))
        for path in (store.write_lock,lease_path):
            fd=os.open(path,os.O_RDONLY)
            try:
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:pass
                else:raise RuntimeError('Child did not retain lifecycle lock')
            finally:os.close(fd)
        require('child_retains_power_and_single_worker_locks',True)
        before_local=store.status()['recordings'];record();require('local_recording_continues_during_nfs_outage',store.status()['recordings']==before_local+1)
        status,data=get('/api/recordings/'+first+'/audio.wav')
        require('authenticated_local_playback_continues_during_nfs_outage',status==200 and hashlib.sha256(data).hexdigest()==payload['metadata']['wav_sha256'])
        require('web_health_remains_available',get('/api/health')[0]==200)
        os.kill(server.pid,signal.SIGCONT);stopped=False
        resumed=finish(blocked);require('same_blocked_child_completes_after_server_returns',resumed.get('ok') is True)
        require('copy_alone_never_marks_local_index_archived',store.status()['pending_archive']==store.status()['recordings'] and not store.delete_completed(first))
        pinned_id=record();pinned_value=value(pinned_id);pinned=start(pinned_value,pause=True)
        require('real_nfs_descriptor_verified_before_detach',bool(select.select([pinned.fixture_progress],[],[],12)[0]) and os.read(pinned.fixture_progress,1)==b'1')
        os.close(pinned.fixture_progress);pinned.fixture_progress=None
        subprocess.run(['umount','-l',str(client)],check=True,capture_output=True,timeout=8);mounted=False
        os.write(pinned.fixture_gate,b'1');os.close(pinned.fixture_gate);pinned.fixture_gate=None
        detached=finish(pinned)
        require('detached_mount_cannot_be_acknowledged',detached.get('ok') is False)
        require('pinned_copy_never_falls_back_to_local_directory',not list(client.iterdir()))
        mount();mounted=True
        repaired=finish(start(value(pinned_id)))
        require('reattached_pinned_copy_reconciles_idempotently',repaired.get('ok') is True)
        subprocess.run(['umount',str(client)],check=True,capture_output=True,timeout=8);mounted=False
        require('underlying_local_mountpoint_is_empty',not list(client.iterdir()))
        absent=finish(start(value(first)))
        require('unmounted_nfs_never_writes_local_fallback',absent.get('ok') is False and not list(client.iterdir()))
        mount();mounted=True;restored=finish(start(value(first)))
        require('remount_revalidates_without_duplicates',restored.get('ok') is True and restored['relative']==online['relative'])
        conflict_id=record();foreign=export/date/(store.owner+'-'+conflict_id+'.wav')
        foreign.write_bytes(b'synthetic foreign file; do not replace');result=finish(start(value(conflict_id)))
        require('foreign_final_file_is_never_overwritten',result.get('ok') is False and foreign.read_bytes()==b'synthetic foreign file; do not replace')
        require('foreign_conflict_never_publishes_commit_json',not foreign.with_suffix('.json').exists())
        require('success_removes_its_own_part_files',not list(export.rglob('*.part')))
        queue_store=None;queue_now=[1700000100]
        def open_queue_store():
            local=RecordingStore(root/'queued-recordings',root/'queued-writes.lock',wall=lambda:queue_now[0],
                                 archive_required=True,archive_target={'directory':str(client),'source':'127.0.0.1:/dmr'})
            local.recover();return local,ArchiveQueue(local,wall=lambda:queue_now[0])
        def queued_record():
            handle=queue_store.start(parse(packet()),'NET',time.monotonic())
            queue_store.write(handle,pcm);queue_store.finish(handle,{'ended_reason':'ptt_release'});return handle['id']
        def queue_operation(callback):
            # Retain BOTH parent locks through local receipt/failure commit.
            guard=os.open(queue_store.write_lock,os.O_RDONLY|os.O_NOFOLLOW)
            lease=os.open(lease_path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
            try:
                fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB);fcntl.flock(guard,fcntl.LOCK_SH|fcntl.LOCK_NB)
                ticket=archive_queue.claim()
                if ticket is None:raise RuntimeError('Expected queued recording')
                result=finish(start(ticket,source_store=queue_store,lifecycle=(guard,lease)))
                callback(ticket,result)
                return ticket,result
            finally:os.close(guard);os.close(lease)
        try:
            queue_store,archive_queue=open_queue_store();queued_id=queued_record();archive_queue.discover()
            # Lose a real child success before local acknowledgement.
            old_ticket,old_result=queue_operation(lambda ticket,result:None)
            require('durable_queue_remote_commit_without_ack_stays_pending',old_result.get('ok') is True and queue_store.status()['pending_archive']==1)
            remote=export/old_result['relative'];remote_wav=remote.with_suffix('.wav')
            remote_inode=remote_wav.stat().st_ino;before_remote={p.name for p in remote.parent.iterdir()}
            queue_store.close();queue_store,archive_queue=open_queue_store()
            def acknowledge_reopened(ticket,result):
                require('durable_queue_reopen_rejects_old_attempt',ticket['id']==queued_id and ticket['attempt']!=old_ticket['attempt'] and not archive_queue.acknowledge(old_ticket,old_result))
                require('real_child_receipt_commits_queue_and_index',result.get('ok') is True and archive_queue.acknowledge(ticket,result) and queue_store.status()['pending_archive']==0)
            queue_operation(acknowledge_reopened)
            require('lost_ack_retry_preserves_existing_remote_pair',remote_wav.stat().st_ino==remote_inode and before_remote=={p.name for p in remote.parent.iterdir()})
            queue_now[0]+=1;offline_id=queued_record();archive_queue.discover()
            subprocess.run(['umount',str(client)],check=True,capture_output=True,timeout=8);mounted=False
            def offline(ticket,result):
                require('offline_queue_failure_remains_protected',result.get('ok') is False and archive_queue.failed(ticket) and not queue_store.delete_completed(offline_id) and not list(client.iterdir()))
            queue_operation(offline)
            queue_store.close();queue_store,archive_queue=open_queue_store()
            require('offline_queue_backoff_survives_store_reopen',archive_queue.claim() is None and archive_queue.status()['retrying']==1)
            mount();mounted=True;queue_now[0]+=5
            def online(ticket,result):
                require('restored_mount_queue_retry_commits_real_pair',ticket['id']==offline_id and result.get('ok') is True and archive_queue.acknowledge(ticket,result) and queue_store.status()['pending_archive']==0)
            queue_operation(online)
        finally:
            if queue_store is not None:queue_store.close()
        import importlib.util
        spec=importlib.util.spec_from_file_location('nfs_supervisor_test',Path(__file__).with_name('recording-nfs-supervisor-selftest.py'))
        supervisor_test=importlib.util.module_from_spec(spec);spec.loader.exec_module(supervisor_test)
        def unmount():
            nonlocal mounted
            subprocess.run(['umount',str(client)],check=True,capture_output=True,timeout=8);mounted=False
        def remount():
            nonlocal mounted
            mount();mounted=True
        supervisor_test.run(root,client,export,server,pcm,require,wait,remount,unmount,get)
        spec=importlib.util.spec_from_file_location('nfs_runtime_test',Path(__file__).with_name('recording-nfs-runtime-selftest.py'))
        runtime_test=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime_test)
        runtime_test.run(root,client,export,server,fixture.parent/'libdmr-audio.so',require,wait)
        return {'passed':all(CHECKS.values()),'checks':CHECKS,'scope':'Real kernel NFSv4, loopback Ganesha, child processes and local authenticated HTTP; durable queues, automatic supervisor and real parent SIGKILL; full app Runtime with synthetic two-slot UDP; not kernel queue reboot or Pi RF acceptance','architecture':platform.machine(),'nfs_server_version':subprocess.check_output(['dpkg-query','-W','nfs-ganesha'],text=True).strip().split()[-1],'production_default_nfs_enabled':False,'test_runtime_nfs_enabled':True,'persistent_queue_store_reopen_tested':True,'automatic_archive_scheduler_tested':True,'archive_supervisor_sigkill_tested':True,'full_recording_runtime_tested':True,'archive_queue_kernel_reboot_tested':False,'physical_hotspot_changed':False}
    finally:
        if stopped:os.kill(server.pid,signal.SIGCONT)
        for job in jobs:
            for name in ('fixture_gate','fixture_progress'):
                descriptor=getattr(job,name,None)
                if descriptor is not None:os.close(descriptor);setattr(job,name,None)
            if job.poll() is None:
                job.terminate()
                try:job.communicate(timeout=5)
                except subprocess.TimeoutExpired:job.kill();job.communicate(timeout=5)
        if http_server:http_server.shutdown();http_server.server_close();http_thread.join(timeout=3)
        if rpc_server:rpc_server.shutdown();rpc_server.server_close();rpc_thread.join(timeout=3)
        if auth:auth.db.close()
        if state:state.close()
        if store:store.close()
        if mounted:subprocess.run(['umount',str(client)],capture_output=True,timeout=8)
        for process in (server,rpc):
            process.terminate()
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
        log.close();temporary.cleanup()
if __name__=='__main__':
    try:report=main()
    except Exception as error:report={'passed':False,'checks':CHECKS,'last_child':LAST_CHILD,'error':type(error).__name__+': '+str(error)}
    if os.environ.get('DMR_NFS_REPORT')=='1':Path('/results/nfs-copy-result.json').write_text(json.dumps(report,indent=2)+'\n')
    print('DMR_NFS_COPY_SELFTEST='+json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed'] else 1)
