import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import wave
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.recording_store import RecordingStore,shared_write_lock
from test_recording_dmr import packet

class StoreTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.directory=self.root/'recordings'
        self.lock=self.root/'writes.lock'
        self.store=RecordingStore(self.directory,self.lock,wall=lambda:1700000000)
    def tearDown(self):
        for handle in list(self.store.active.values()):self.store.abort(handle,'test_cleanup')
        self.store.close();self.temp.cleanup()
    def record(self,slot=1,target=9,direction='RF'):
        p=parse(packet(slot=slot,target=target))
        h=self.store.start(p,direction,0)
        self.store.write(h,b'\x01\x00'*480)
        self.store.finish(h,dict(ended_reason='ptt_release',packets=1,missing_packets=0,corrected_bits=0,erased_frames=0))
        return h['id']
    def test_completed_wav_index_filters_and_seekable_fd(self):
        first=self.record();second=self.record(slot=2,target=10,direction='NET')
        listed=self.store.listing(slot=2,target=10,start=1699999999,end=1700000001)
        self.assertEqual([r['id'] for r in listed['items']],[second])
        fd,size=self.store.open_audio(first)
        with os.fdopen(fd,'rb') as file,wave.open(file,'rb') as audio:
            self.assertEqual((audio.getnchannels(),audio.getsampwidth(),audio.getframerate(),audio.getnframes()),(1,2,8000,480))
            self.assertEqual(size,1004)
        self.assertEqual(self.store.status()['recordings'],2)
        page=self.store.listing(limit=1)
        next_page=self.store.listing(limit=1,before=page['next'])
        self.assertNotEqual(page['items'][0]['id'],next_page['items'][0]['id'])
        self.assertIsNone(next_page['next'])
    def test_active_write_prevents_power_exclusive_and_releases_after_finish(self):
        h=self.store.start(parse(packet()),'RF',0)
        fd=os.open(self.lock,os.O_RDWR)
        try:
            with self.assertRaises(BlockingIOError):fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(self.store.status()['active_writers'],1)
            self.store.write(h,b'\x01\x00'*480)
            self.store.finish(h,dict(ended_reason='ptt_release'))
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):self.store.start(parse(packet()),'RF',.1)
        finally:os.close(fd)
    def test_privacy_abort_leaves_no_playable_or_indexed_audio(self):
        h=self.store.start(parse(packet()),'RF',0)
        self.store.write(h,bytes(960));self.store.abort(h,'privacy')
        self.assertEqual(self.store.listing()['items'],[])
        self.assertEqual(list(self.store.staging.iterdir()),[])
        self.assertEqual(self.store.status()['active_writers'],0)
    def test_directory_marker_and_single_instance(self):
        with self.assertRaises(BlockingIOError):RecordingStore(self.directory,self.lock)
        other=self.root/'foreign';other.mkdir(mode=0o700);(other/'keep.txt').write_text('keep')
        with self.assertRaises(ValueError):RecordingStore(other,self.lock)
        self.assertEqual((other/'keep.txt').read_text(),'keep')
        link=self.root/'link';link.symlink_to(self.directory,target_is_directory=True)
        with self.assertRaises(ValueError):RecordingStore(link,self.lock)
    def test_symlink_and_hardlink_audio_never_served(self):
        identifier=self.record()
        meta=self.store.listing()['items'][0]
        row=self.store.db.execute('SELECT relative FROM recordings WHERE id=?',(identifier,)).fetchone()
        audio=self.directory/row[0]/'audio.wav'
        saved=audio.with_name('saved.wav');audio.rename(saved)
        audio.symlink_to(saved)
        with self.assertRaises(OSError):self.store.open_audio(identifier)
        audio.unlink();os.link(saved,audio)
        with self.assertRaises(ValueError):self.store.open_audio(identifier)
    def test_renamed_directory_or_unsafe_filters_fail_closed(self):
        for options in ({'slot':True},{'limit':1000},{'target':'9'},{'start':float('nan')},{'before':{'id':'../x','created':1}}):
            with self.assertRaises(ValueError):self.store.listing(**options)
        for identifier in ('../index.sqlite3','x'*32,'0'*32):
            with self.assertRaises((ValueError,FileNotFoundError)):self.store.open_audio(identifier)
        self.directory.rename(self.root/'moved');self.directory.mkdir(mode=0o700)
        with self.assertRaises(ValueError):self.store.status()
    def test_index_commit_crash_reconciles_completed_pair(self):
        old=self.store._index
        def fail(*_):raise sqlite3.OperationalError('synthetic crash before index')
        self.store._index=fail
        h=self.store.start(parse(packet()),'RF',0);self.store.write(h,bytes(960))
        with self.assertRaises(sqlite3.OperationalError):self.store.finish(h,{'ended_reason':'ptt_release'})
        self.store._index=old
        self.assertEqual(self.store.status()['recordings'],0)
        self.store.recover();self.assertEqual(self.store.status()['recordings'],1)
        self.store.recover();self.assertEqual(self.store.status()['recordings'],1)
    def test_process_crash_keeps_unfinished_ptt_private_and_not_playable(self):
        self.store.close()
        code="""from pathlib import Path
import os
from dmr_dashboard.recording_store import RecordingStore
from dmr_dashboard.recording_dmr import parse
from test_recording_dmr import packet
store=RecordingStore(Path(__import__('sys').argv[1]),Path(__import__('sys').argv[2]),wall=lambda:1700000000)
h=store.start(parse(packet()),'RF',0)
for _ in range(5):store.write(h,b'\\x01\\x00'*480)
h['file'].flush();os.fsync(h['file'].fileno())
os._exit(0)
"""
        subprocess.run([sys.executable,'-B','-c',code,str(self.directory),str(self.lock)],check=True)
        self.store=RecordingStore(self.directory,self.lock)
        self.assertEqual(self.store.recover(),0)
        self.assertEqual(self.store.listing()['items'],[])
        self.assertEqual(self.store.status()['incomplete_segments'],1)
        self.assertEqual(self.store.recover(),0)
        self.assertEqual(len(list(self.store.staging.iterdir())),1)
    def test_aborted_tombstone_cannot_recover_as_audio(self):
        old=self.store._remove_stage
        def fail(*_):raise OSError('synthetic unlink failure')
        self.store._remove_stage=fail
        h=self.store.start(parse(packet()),'RF',0);self.store.write(h,bytes(960))
        with self.assertRaises(OSError):self.store.abort(h,'privacy')
        self.store._remove_stage=old
        self.assertEqual(self.store.recover(),0)
        self.assertEqual(self.store.listing()['items'],[])
        self.assertEqual(list(self.store.staging.iterdir()),[])
    def test_audio_is_not_listed_before_finalization_and_write_limit(self):
        h=self.store.start(parse(packet()),'RF',0)
        self.assertEqual(self.store.listing()['items'],[])
        with self.assertRaises(FileNotFoundError):self.store.open_audio(h['id'])
        with self.assertRaises(ValueError):self.store.write(h,b'x')
        with self.assertRaises(ValueError):self.store.write(h,bytes(4800002))
        with self.assertRaises(ValueError):self.store.close()

    def test_abort_tombstone_write_failure_never_publishes_pcm_on_recovery(self):
        from unittest.mock import patch
        h=self.store.start(parse(packet()),'RF',0);self.store.write(h,bytes(960))
        with patch('dmr_dashboard.recording_store._atomic',side_effect=OSError('synthetic ENOSPC')):
            with self.assertRaises(OSError):self.store.abort(h,'privacy')
        self.assertEqual(self.store.recover(),0)
        self.assertEqual(self.store.listing()['items'],[])
        self.assertEqual(self.store.status()['incomplete_segments'],1)
    def test_complete_stage_survives_rename_failure_and_recovers(self):
        from unittest.mock import patch
        h=self.store.start(parse(packet()),'RF',0);self.store.write(h,bytes(960))
        with patch('dmr_dashboard.recording_store.os.rename',side_effect=OSError('synthetic rename failure')):
            with self.assertRaises(OSError):self.store.finish(h,{'ended_reason':'ptt_release'})
        self.assertEqual(self.store.recover(),1)
        self.assertEqual(self.store.status()['recordings'],1)
        self.assertEqual(self.store.listing()['items'][0]['ended_reason'],'ptt_release')
