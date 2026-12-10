"""Real NFS background supervisor and SIGKILL recovery, isolated fixture only."""
import hashlib,json,os,signal,subprocess,sys,threading,time
from pathlib import Path
from dmr_dashboard.recording_archiver import Archiver
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.recording_store import RecordingStore
from test_recording_dmr import packet

def run(root,client,export,server,pcm,require,wait,mount,unmount,get):
    stores=[];runners=[];threads=[];supervisor=None;orphan=None;paused=False
    now=[1700000200];target={'directory':str(client),'source':'127.0.0.1:/dmr'}
    lease=root/'supervisor.lock';write_lock=root/'supervisor-writes.lock'
    def open_store(name):
        s=RecordingStore(root/name,write_lock,wall=lambda:now[0],archive_required=True,archive_target=target)
        s.recover();stores.append(s);return s
    def record(s):
        h=s.start(parse(packet()),'RF',0);s.write(h,pcm);s.finish(h,{'ended_reason':'ptt_release'});return h['id']
    def start(s,enabled=True):
        r=Archiver([s],lease,enabled=enabled);runners.append(r);return r
    def background(r):
        stop=threading.Event()
        def work():
            while not stop.is_set():r.tick();stop.wait(.02)
        t=threading.Thread(target=work,daemon=True);threads.append((stop,t));t.start();return stop,t
    def stop_thread(pair):
        stop,t=pair;stop.set();t.join(timeout=3)
        if t.is_alive():raise RuntimeError('Supervisor fixture thread did not stop')
    def available(path):
        import fcntl
        fd=os.open(path,os.O_RDONLY)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);return True
            except BlockingIOError:return False
        finally:os.close(fd)
    def terminal(pid):
        try:return Path('/proc/'+str(pid)+'/stat').read_text().split(') ',1)[1].split()[0]=='Z'
        except FileNotFoundError:return True
    try:
        store=open_store('automatic-recordings');record(store)
        runner=start(store);pair=background(runner)
        wait(lambda:store.status()['pending_archive']==0 and runner.status()['completed']>=1,12)
        require('background_supervisor_archives_without_manual_queue_calls',runner.status()['completed']==1)
        os.kill(server.pid,signal.SIGSTOP);paused=True
        identifier=record(store)
        wait(lambda:runner.status()['busy'] and runner.job is not None,8);time.sleep(.3)
        require('background_hard_nfs_child_remains_isolated',runner.job['process'].poll() is None)
        second=record(store);fd,_=store.open_audio(second)
        try:audible=os.pread(fd,38444,0)
        finally:os.close(fd)
        require('background_outage_keeps_new_local_wav_and_http',hashlib.sha256(audible[44:]).hexdigest()==hashlib.sha256(pcm).hexdigest() and get('/api/health')[0]==200)
        require('background_active_child_holds_reboot_guard',not available(write_lock) and not available(lease))
        os.kill(server.pid,signal.SIGCONT);paused=False
        wait(lambda:store.status()['pending_archive']==0 and not runner.status()['busy'],15)
        require('background_server_recovery_drains_both_pending_calls',runner.status()['completed']==3)
        unmount();identifier=record(store)
        wait(lambda:runner.status()['failed']>=1 and not runner.status()['busy'],10)
        require('background_unmounted_nfs_keeps_local_pending',store.status()['pending_archive']==1 and not list(client.iterdir()) and not store.delete_completed(identifier))
        stop_thread(pair);runner.close();store.close()
        store=open_store('automatic-recordings');runner=start(store);pair=background(runner)
        time.sleep(.15)
        require('background_restart_preserves_retry_backoff',runner.job is None and store.status()['pending_archive']==1)
        mount();now[0]+=5
        wait(lambda:store.status()['pending_archive']==0 and runner.status()['completed']>=1,12)
        require('background_remount_automatically_retries_durable_job',runner.status()['completed']==1)
        stop_thread(pair);runner.close();store.close()

        # Actual process death: the NAS child does not inherit Store/SQLite FDs.
        crashed=open_store('crashed-supervisor');identifier=record(crashed);owner=crashed.owner;crashed.close()
        helper=root/'archive-supervisor-process.py';progress=root/'supervisor-child.json'
        helper.write_text("""import json,os,sys,time
from pathlib import Path
from dmr_dashboard.recording_store import RecordingStore
from dmr_dashboard.recording_archiver import Archiver
root,lease,write_lock,progress=map(Path,sys.argv[1:])
store=RecordingStore(root,write_lock);store.recover()
runner=Archiver([store],lease,enabled=True)
while True:
 runner.tick()
 if runner.job is not None and not progress.exists():
  temporary=progress.with_suffix('.part')
  temporary.write_text(json.dumps({'child':runner.job['process'].pid}))
  os.replace(temporary,progress)
 time.sleep(.02)
""")
        os.kill(server.pid,signal.SIGSTOP);paused=True
        supervisor=subprocess.Popen([sys.executable,'-B',str(helper),str(root/'crashed-supervisor'),str(lease),str(write_lock),str(progress)],
                                    close_fds=True,start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        wait(lambda:progress.is_file(),8);orphan=json.loads(progress.read_text())['child'];time.sleep(.3)
        require('known_nfs_child_alive_before_parent_crash',not terminal(orphan) and not available(lease))
        supervisor.kill();supervisor.wait(timeout=5)
        require('actual_supervisor_sigkill_is_terminal',supervisor.returncode==-signal.SIGKILL)
        reopened=open_store('crashed-supervisor');observer=start(reopened,enabled=False);observer.tick()
        require('orphan_does_not_hold_store_instance_or_database',reopened.status()['pending_archive']==1)
        require('new_supervisor_detects_foreign_child_and_defers_copy',observer.status()['foreign_worker'] and observer.job is None)
        require('orphan_retains_both_locks_after_parent_sigkill',not available(write_lock) and not available(lease))
        local_second=record(reopened);fd,_=reopened.open_audio(local_second);os.close(fd)
        require('orphan_does_not_block_new_local_recording_or_playback',reopened.status()['recordings']==2 and get('/api/health')[0]==200)
        os.kill(server.pid,signal.SIGCONT);paused=False
        wait(lambda:terminal(orphan),15)
        require('orphan_exits_after_nas_recovers',available(lease) and available(write_lock))
        remote_wav=export/'2023-11-14'/(owner+'-'+identifier+'.wav')
        remote_json=remote_wav.with_suffix('.json')
        require('orphan_remote_pair_survives_lost_ack',remote_wav.is_file() and remote_json.is_file() and reopened.status()['pending_archive']==2)
        inode=remote_wav.stat().st_ino
        observer.close();runner=start(reopened);pair=background(runner)
        wait(lambda:reopened.status()['pending_archive']==0 and runner.status()['completed']>=2,15)
        require('post_crash_automatic_retry_is_idempotent',remote_wav.stat().st_ino==inode and runner.status()['completed']==2)
        stop_thread(pair);runner.close()
    finally:
        if paused:os.kill(server.pid,signal.SIGCONT)
        for pair in threads:stop_thread(pair)
        for r in runners:r.close()
        if supervisor is not None and supervisor.poll() is None:
            supervisor.terminate()
            try:supervisor.wait(timeout=3)
            except subprocess.TimeoutExpired:supervisor.kill();supervisor.wait(timeout=3)
        if orphan is not None and not terminal(orphan):
            os.kill(orphan,signal.SIGKILL);wait(lambda:terminal(orphan),5)
        for s in stores:s.close()
