"""Local durable queue transactions; synthetic receipts do not prove NAS I/O."""
import copy
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from dmr_dashboard.recording_archive import ArchiveQueue
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.recording_store import RecordingStore
from test_recording_dmr import packet

class ArchiveQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.now=1700000000
        self.target={'directory':'/mnt/nas/synthetic-recordings','source':'synthetic:/dmr'}
        self.open()
    def open(self,*,required=True,target=True):
        self.store=RecordingStore(self.root/'recordings',self.root/'writes.lock',wall=lambda:self.now,
            archive_required=required,archive_target=self.target if target else None)
        self.store.recover();self.queue=ArchiveQueue(self.store,wall=lambda:self.now)
    def tearDown(self):
        self.store.close();self.temp.cleanup()
    def record(self):
        handle=self.store.start(parse(packet()),'RF',0);self.store.write(handle,b'\\1\\0'*480)
        self.store.finish(handle,{'ended_reason':'ptt_release'});return handle['id']
    def receipt(self,ticket):
        # Deliberately synthetic unit receipt; the real-NFS fixture tests the
        # child-generated receipt separately.
        date=datetime.fromtimestamp(ticket['metadata']['created'],timezone.utc).strftime('%Y-%m-%d')
        return dict(ok=True,format=1,owner=self.store.owner,id=ticket['id'],attempt=ticket['attempt'],
                    wav_sha256=ticket['metadata']['wav_sha256'],metadata_sha256=ticket['metadata_sha256'],
                    mount_source=ticket['mount_source'],relative=date+'/'+self.store.owner+'-'+ticket['id'])
    def test_unconfirmed_queue_never_grants_cleanup_and_payload_has_fixed_target(self):
        identifier=self.record();self.assertEqual(self.queue.discover(),1);self.assertEqual(self.queue.discover(),0)
        ticket=self.queue.claim()
        self.assertEqual((ticket['destination'],ticket['mount_source']),(self.target['directory'],self.target['source']))
        self.assertEqual(ticket['metadata']['archive_target'],self.target)
        self.assertFalse(self.store.delete_completed(identifier));self.assertEqual(self.queue.status()['queued'],1)
    def test_wrong_receipts_never_acknowledge_including_bool_format_or_extra_keys(self):
        self.record();self.queue.discover();ticket=self.queue.claim();receipt=self.receipt(ticket)
        for key,value in [('ok',False),('attempt','0'*32),('owner','1'*32),('id','2'*32),
                          ('wav_sha256','3'*64),('metadata_sha256','4'*64),('mount_source','other:/dmr'),
                          ('relative','wrong/path'),('format',True),('extra',1)]:
            bad={**receipt,key:value}
            with self.subTest(key=key):self.assertFalse(self.queue.acknowledge(ticket,bad))
        self.assertEqual(self.store.status()['pending_archive'],1)
    def test_exact_ack_is_atomic_idempotent_and_cleanup_removes_queue_row(self):
        identifier=self.record();self.queue.discover();ticket=self.queue.claim();receipt=self.receipt(ticket)
        self.assertTrue(self.queue.acknowledge(ticket,receipt));self.assertTrue(self.queue.acknowledge(ticket,receipt))
        self.assertEqual(self.store.listing()['items'][0]['archive'],'archived')
        self.assertTrue(self.store.delete_completed(identifier))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM recording_archives').fetchone()[0],0)
    def test_queue_and_pending_recover_after_restart_with_new_attempt(self):
        identifier=self.record();self.queue.discover();ticket=self.queue.claim();owner=self.store.owner
        self.store.close();self.open()
        self.assertEqual(self.store.owner,owner);self.assertFalse(self.store.delete_completed(identifier))
        new=self.queue.claim();self.assertNotEqual(ticket['attempt'],new['attempt'])
        self.assertFalse(self.queue.acknowledge(ticket,self.receipt(ticket)))
        self.assertTrue(self.queue.acknowledge(new,self.receipt(new)))
    def test_database_rebuild_keeps_original_nas_even_after_configuration_change(self):
        self.record();self.queue.discover();ticket=self.queue.claim()
        self.store.close()
        for name in ('index.sqlite3','index.sqlite3-wal','index.sqlite3-shm'):
            path=self.root/'recordings'/name
            if path.exists():path.unlink()
        self.target={'directory':'/mnt/other/new-nas','source':'other:/new'};self.open()
        self.assertEqual(self.queue.discover(),1)
        new=self.queue.claim()
        self.assertEqual(new['destination'],ticket['destination']);self.assertEqual(new['mount_source'],ticket['mount_source'])
        self.assertEqual(self.store.status()['pending_archive'],1)
    def test_backoff_survives_restart_and_does_not_starve_next_recording(self):
        first=self.record();self.queue.discover();ticket=self.queue.claim()
        self.assertTrue(self.queue.failed(ticket));self.assertIsNone(self.queue.claim())
        self.assertFalse(self.queue.acknowledge(ticket,self.receipt(ticket)))
        self.now+=1;second=self.record();self.queue.discover();other=self.queue.claim()
        self.assertEqual(other['id'],second);self.assertTrue(self.queue.acknowledge(other,self.receipt(other)))
        self.store.close();self.open();self.assertIsNone(self.queue.claim())
        self.now+=4;retry=self.queue.claim();self.assertEqual(retry['id'],first)
        self.assertNotEqual(retry['attempt'],ticket['attempt'])
    def test_retry_clock_backstep_is_bounded_and_delay_caps_at_300_seconds(self):
        self.record();self.queue.discover()
        for index in range(10):
            ticket=self.queue.claim();self.assertIsNotNone(ticket)
            self.assertTrue(self.queue.failed(ticket))
            delay=self.store.db.execute('SELECT retry_at FROM recording_archives').fetchone()[0]-self.now
            self.assertEqual(delay,min(300,5*2**min(index,6)));self.now+=delay
        ticket=self.queue.claim();self.queue.failed(ticket);self.now-=3600
        self.assertIsNotNone(self.queue.claim())
    def test_missing_target_remains_protected_without_silently_adopting_nas(self):
        self.store.close();self.open(target=False)
        identifier=self.record();self.assertEqual(self.queue.discover(),1)
        self.assertIsNone(self.queue.claim());self.assertEqual(self.queue.status()['invalid'],1)
        self.assertFalse(self.store.delete_completed(identifier))
    def test_local_commit_failure_rolls_back_index_and_queue_together(self):
        self.record();self.queue.discover();ticket=self.queue.claim();receipt=self.receipt(ticket)
        self.store.db.execute("""CREATE TRIGGER synthetic_commit_failure BEFORE UPDATE OF state ON recording_archives
            WHEN NEW.state='archived' BEGIN SELECT RAISE(ABORT,'synthetic storage error'); END""")
        self.store.db.commit()
        with self.assertRaises(sqlite3.IntegrityError):self.queue.acknowledge(ticket,receipt)
        self.assertEqual(self.store.listing()['items'][0]['archive'],'pending')
        self.assertEqual(self.queue.status()['queued'],1)
        self.store.db.execute('DROP TRIGGER synthetic_commit_failure');self.store.db.commit()
        self.assertTrue(self.queue.acknowledge(ticket,receipt))
    def test_queue_never_commits_a_prior_unfinished_writer_transaction(self):
        identifier=self.record()
        self.store.db.execute("UPDATE recordings SET archive='synthetic_uncommitted' WHERE id=?",(identifier,))
        self.assertTrue(self.store.db.in_transaction)
        with self.assertRaises(OSError):self.queue.discover()
        self.assertTrue(self.store.db.in_transaction)
        self.store.db.rollback()
        self.assertEqual(self.store.listing()['items'][0]['archive'],'pending')
        self.assertEqual(self.queue.discover(),1)

    def test_late_failure_or_receipt_cannot_change_a_newer_claim(self):
        self.record();self.queue.discover();old=self.queue.claim();new=self.queue.claim()
        self.assertFalse(self.queue.failed(old));self.assertFalse(self.queue.acknowledge(old,self.receipt(old)))
        tampered=copy.deepcopy(new);tampered['destination']='/mnt/new/synthetic'
        self.assertFalse(self.queue.acknowledge(tampered,self.receipt(new)))
        self.assertTrue(self.queue.acknowledge(new,self.receipt(new)))

if __name__=='__main__':unittest.main()
