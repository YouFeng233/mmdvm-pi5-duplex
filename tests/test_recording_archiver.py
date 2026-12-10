"""Real process/FD supervision with synthetic receipts; no successful NAS claim."""
import fcntl
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock
from dmr_dashboard.recording_archiver import Archiver
from dmr_dashboard.recording_store import RecordingStore
from dmr_dashboard.recording_dmr import parse
from test_recording_dmr import packet

def wait(predicate,seconds=5):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.02)
    raise AssertionError('Known process condition timed out')

class ArchiverTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.now=1700000000
        self.stores=[];self.runners=[];self.children=[]
        self.store=self.new_store('recordings')
        self.lease=self.root/'archive.lock'
        self.script=self.root/'synthetic-child.py'
        self.script.write_text("""import argparse,datetime,json,os,signal,time
p=argparse.ArgumentParser()
for k in ('request','audio','guard','lease'):p.add_argument('--'+k+'-fd',type=int)
p.add_argument('--mode');a=p.parse_args()
if a.mode=='wait':
 signal.signal(signal.SIGTERM,signal.SIG_IGN)
 print('ready',flush=True)
 while True:time.sleep(.05)
if a.mode=='noise':
 print('x'*100000,flush=True);raise SystemExit
v=json.loads(os.pread(a.request_fd,32768,0));m=v['metadata']
date=datetime.datetime.fromtimestamp(m['created'],datetime.timezone.utc).strftime('%Y-%m-%d')
r=dict(ok=True,format=1,owner=v['owner'],id=v['id'],attempt=v['attempt'],wav_sha256=m['wav_sha256'],
 metadata_sha256=v['metadata_sha256'],mount_source=v['mount_source'],relative=date+'/'+v['owner']+'-'+v['id'])
if a.mode=='forged':r['attempt']='0'*32
print(json.dumps(r),flush=True)
""")
    def new_store(self,name):
        store=RecordingStore(self.root/name,self.root/'writes.lock',wall=lambda:self.now,archive_required=True,
                             archive_target={'directory':'/mnt/synthetic-unmounted/archive','source':'synthetic:/dmr'})
        self.stores.append(store);return store
    def record(self,store=None):
        store=store or self.store
        h=store.start(parse(packet()),'RF',0);store.write(h,bytes([1,0])*480);store.finish(h,{'ended_reason':'ptt_release'})
        return h['id']
    def runner(self,mode=None,stores=None,enabled=True):
        runner=Archiver(stores or [self.store],self.lease,enabled=enabled);self.runners.append(runner)
        if mode:runner._command=lambda *fds:[sys.executable,'-B',str(self.script),'--mode',mode,
                     '--request-fd',str(fds[0]),'--audio-fd',str(fds[1]),'--guard-fd',str(fds[2]),'--lease-fd',str(fds[3])]
        return runner
    def completed(self,runner):
        runner.tick();wait(lambda:(runner.tick() or runner.job is None))
    def exclusive_available(self,path):
        fd=os.open(path,os.O_RDONLY)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);return True
            except BlockingIOError:return False
        finally:os.close(fd)
    def tearDown(self):
        for runner in self.runners:runner.close()
        for child in self.children:
            if child.poll() is None:child.kill()
            child.wait(timeout=3)
        for store in self.stores:store.close()
        self.temp.cleanup()
    def test_disabled_never_discovers_or_starts_but_creates_private_lease(self):
        self.record();r=self.runner(enabled=False);r.tick()
        self.assertIsNone(r.job);self.assertFalse(r.status()['busy'])
        self.assertEqual(self.lease.stat().st_mode&0o777,0o600)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM recording_archives').fetchone()[0],0)
    @unittest.skipUnless(os.environ.get('DMR_RECORDING_NFS_TEST')=='isolated','requires isolated child UID opt-in')
    def test_real_child_rejects_unmounted_nas_and_persists_backoff(self):
        identifier=self.record();r=self.runner();self.completed(r)
        self.assertEqual(self.store.status()['pending_archive'],1)
        self.assertEqual(r.status()['failed'],1);self.assertIsNone(r.queues[0].claim())
        self.assertFalse(self.store.delete_completed(identifier))
        self.assertTrue(self.exclusive_available(self.store.write_lock))
    def test_exclusive_power_guard_defers_without_claim_or_queue_warning(self):
        self.record();r=self.runner('success')
        guard=os.open(self.store.write_lock,os.O_RDONLY)
        try:
            fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with mock.patch.object(r.queues[0],'claim') as claim, mock.patch('dmr_dashboard.recording_archiver.logging.exception') as log:
                r.tick();claim.assert_not_called();log.assert_not_called()
            self.assertIsNone(r.job);self.assertFalse(r.status()['busy'])
            self.assertEqual(r.status()['warning'],'')
            self.assertTrue(self.exclusive_available(self.lease))
        finally:os.close(guard)
        self.completed(r)
        self.assertEqual(r.status()['completed'],1)
    @unittest.skipUnless(os.geteuid()==0,'maintenance marker is owned by root')
    def test_maintenance_pause_survives_parent_restart_and_preserves_pending(self):
        self.record();pause=self.root/'maintenance.json';pause.write_bytes(b'root opaque pause');pause.chmod(0o600)
        runner=self.runner('success');runner.maintenance_pause=pause;runner.tick()
        self.assertTrue(runner.status()['paused']);self.assertFalse(runner.status()['busy']);self.assertIsNone(runner.job)
        self.assertTrue(self.exclusive_available(self.lease));runner.close()
        newer=self.runner('success');newer.maintenance_pause=pause;newer.tick()
        self.assertTrue(newer.status()['paused']);self.assertIsNone(newer.job)
        pause.unlink();self.completed(newer)
        self.assertFalse(newer.status()['paused']);self.assertEqual(newer.status()['warning'],'')
        self.assertEqual(newer.status()['completed'],1)
    @unittest.skipUnless(os.geteuid()==0,'maintenance marker is owned by root')
    def test_unsafe_pause_never_advertises_known_idle(self):
        self.record();pause=self.root/'maintenance.json';pause.write_bytes(b'unsafe');pause.chmod(0o666)
        runner=self.runner('success');runner.maintenance_pause=pause;runner.tick()
        self.assertTrue(runner.status()['busy']);self.assertIsNone(runner.job)
    def test_forged_receipt_is_rejected_with_recording_protected(self):
        identifier=self.record();r=self.runner('forged');self.completed(r)
        self.assertFalse(self.store.delete_completed(identifier));self.assertEqual(r.status()['failed'],1)
        self.assertTrue(self.exclusive_available(self.lease))
    def test_noisy_child_is_bounded_killed_and_does_not_block_next_tick(self):
        self.record();r=self.runner('noise');r.tick();child=r.job['process'];self.children.append(child)
        self.completed(r)
        self.assertLessEqual(len(r.status()['warning']),200)
        self.assertIsNotNone(child.poll());self.assertEqual(r.status()['failed'],1)
        self.assertEqual(self.store.status()['pending_archive'],1)
    def test_spawn_failure_preserves_pending_and_releases_both_locks(self):
        self.record();r=self.runner();r._command=lambda *args:['/no-such-dmr-synthetic-executable']
        r.tick();self.assertIsNone(r.job);self.assertEqual(r.queues[0].status()['retrying'],1)
        self.assertTrue(self.exclusive_available(self.lease));self.assertTrue(self.exclusive_available(self.store.write_lock))
    def test_local_ack_failure_retains_same_completed_child_and_locks_until_commit(self):
        self.record();r=self.runner('success');r.tick();child=r.job['process'];self.children.append(child)
        self.store.db.execute("""CREATE TRIGGER synthetic_ack_failure BEFORE UPDATE OF state ON recording_archives
            WHEN NEW.state='archived' BEGIN SELECT RAISE(ABORT,'synthetic local failure'); END""");self.store.db.commit()
        wait(lambda:child.poll() is not None);r.tick()
        self.assertIs(r.job['process'],child);self.assertTrue(r.status()['busy'])
        self.assertFalse(self.exclusive_available(self.lease));self.assertFalse(self.exclusive_available(self.store.write_lock))
        self.assertEqual(self.store.status()['pending_archive'],1)
        self.store.db.execute('DROP TRIGGER synthetic_ack_failure');self.store.db.commit();r.tick()
        self.assertIsNone(r.job);self.assertEqual(r.status()['completed'],1)
        self.assertTrue(self.exclusive_available(self.store.write_lock))
    def test_one_bad_root_cannot_starve_another_root(self):
        self.record();other=self.new_store('other-recordings');self.record(other)
        self.store.open_audio=lambda identifier:(_ for _ in ()).throw(OSError('synthetic missing source'))
        r=self.runner('success',stores=[self.store,other]);r.tick();self.assertIsNone(r.job)
        self.completed(r);self.assertEqual(other.status()['pending_archive'],0)
        self.assertEqual(self.store.status()['pending_archive'],1)
    def test_surviving_child_keeps_locks_after_bounded_close_and_store_reopen(self):
        self.record();r=self.runner('wait');r.tick();child=r.job['process'];self.children.append(child)
        wait(lambda:child.poll() is None and bool(__import__('select').select([child.stdout],[],[],.02)[0]))
        targets=[os.readlink(p) for p in Path('/proc/'+str(child.pid)+'/fd').iterdir()]
        self.assertFalse(any('index.sqlite' in t or '.instance.lock' in t for t in targets))
        start=time.monotonic();r.close();self.assertLess(time.monotonic()-start,1)
        self.assertIsNone(child.poll());self.assertFalse(self.exclusive_available(self.lease))
        self.assertFalse(self.exclusive_available(self.store.write_lock))
        self.store.close();reopened=RecordingStore(self.root/'recordings',self.root/'writes.lock');self.stores.append(reopened)
        newer=self.runner(enabled=False,stores=[reopened]);newer.tick()
        self.assertTrue(newer.status()['foreign_worker']);self.assertTrue(newer.status()['busy'])
        child.kill();child.wait(timeout=3);newer.tick()
        self.assertFalse(newer.status()['busy']);self.assertTrue(self.exclusive_available(self.store.write_lock))

if __name__=='__main__':unittest.main()
