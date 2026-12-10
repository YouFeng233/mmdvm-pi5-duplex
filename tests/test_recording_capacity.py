import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard.recording_config import DEFAULTS,validate,filesystem_type,require_local
from dmr_dashboard.recording_catalog import Catalog,RecordingPaused
from dmr_dashboard.recording_dmr import parse
from test_recording_dmr import packet

class CapacityTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.now=1700000000.
        self.config=copy.deepcopy(DEFAULTS)
        self.config.update(enabled=True,channels=[{'slot':1,'target':9,'private':False,'direction':'RF'}],
                           limit_bytes=50_000_000_000)
        self.catalog=Catalog(self.config,root=self.root,wall=lambda:self.now)
    def tearDown(self):
        for _,store in self.catalog.stores:
            for handle in list(store.active.values()):store.abort(handle,'test_cleanup')
        self.catalog.close();self.temp.cleanup()
    def record(self,size=960):
        handle=self.catalog.start(parse(packet()),'RF',0)
        self.catalog.write(handle,bytes(size));self.catalog.finish(handle,{'ended_reason':'ptt_release'})
        return handle['id']
    def test_fifty_gigabyte_limit_does_not_preallocate(self):
        self.assertEqual(self.catalog.config['limit_bytes'],50_000_000_000)
        total=sum(p.stat().st_size for p in self.root.rglob('*') if p.is_file())
        self.assertLess(total,1024**2)
    def test_expiry_disabled_preserves_old_completed_audio(self):
        self.record();self.now+=100*86400
        self.catalog.config['retention_days']=0
        self.assertEqual(self.catalog.cleanup()['deleted'],0)
        self.assertEqual(len(self.catalog.listing()['items']),1)
    def test_expired_first_then_oldest_for_quota(self):
        self.catalog.config['limit_bytes']=16*1024**2
        first=self.record(4_800_000)
        self.now+=8*86400
        second=self.record(4_800_000);self.now+=60
        third=self.record(4_800_000)
        result=self.catalog.cleanup(maximum=1,budget_seconds=5)
        self.assertEqual(result['deleted'],1)
        self.assertEqual({item['id'] for item in self.catalog.listing()['items']},{second,third})
        self.catalog.admission()
    def test_quota_uses_oldest_nonexpired_completed_record(self):
        self.catalog.config.update(limit_bytes=16*1024**2,retention_days=0)
        ids=[]
        for _ in range(3):ids.append(self.record(4_800_000));self.now+=1
        self.catalog.cleanup(maximum=16,budget_seconds=5)
        self.assertEqual({item['id'] for item in self.catalog.listing()['items']},set(ids[1:]))
    def test_unconfirmed_archive_protected_even_expired_and_over_limit(self):
        self.catalog.config['limit_bytes']=16*1024**2
        self.catalog.current.archive_required=True
        for _ in range(3):self.record(4_800_000);self.now+=1
        self.now+=8*86400
        self.assertEqual(self.catalog.cleanup(budget_seconds=5)['deleted'],0)
        self.assertEqual(self.catalog.status()['pending_archive'],3)
        with self.assertRaises(RecordingPaused):self.record()
        self.assertEqual(self.catalog.status()['recordings'],3)
    def test_low_disk_pauses_new_recording_without_creating_stage(self):
        class Disk:f_bavail=1;f_frsize=4096
        with patch('dmr_dashboard.recording_catalog.os.statvfs',return_value=Disk()):
            with self.assertRaises(RecordingPaused):self.record()
        self.assertEqual(list(self.catalog.current.staging.iterdir()),[])
    def test_foreign_file_in_owned_complete_directory_never_deleted(self):
        identifier=self.record()
        row=self.catalog.current.db.execute('SELECT relative FROM recordings WHERE id=?',(identifier,)).fetchone()
        folder=self.catalog.current.directory/row[0];(folder/'keep.txt').write_text('keep')
        with self.assertRaises(ValueError):self.catalog.current.delete_completed(identifier)
        self.assertEqual((folder/'keep.txt').read_text(),'keep')
        self.assertEqual(self.catalog.status()['recordings'],1)
    def test_cleanup_journal_recovers_after_index_delete_failure(self):
        identifier=self.record();store=self.catalog.current;database=store.db
        class Fail:
            def execute(self,sql,*args):
                if sql.startswith('DELETE FROM recordings'):raise OSError('synthetic index failure')
                return database.execute(sql,*args)
            def commit(self):return database.commit()
        store.db=Fail()
        with self.assertRaises(OSError):store.delete_completed(identifier)
        store.db=database
        self.assertEqual(len(list(store.trash.iterdir())),1)
        store.recover()
        self.assertEqual(list(store.trash.iterdir()),[])
        self.assertEqual(store.status()['recordings'],0)
    def test_cleanup_bytes_remain_charged_after_index_commit_until_recovered(self):
        identifier=self.record();store=self.catalog.current
        before=store.usage()['completed_bytes']
        with patch.object(store,'_clean_trash',side_effect=OSError('synthetic cleanup failure')):
            with self.assertRaises(OSError):store.delete_completed(identifier)
        usage=store.usage()
        self.assertEqual(usage['completed_bytes'],0)
        self.assertGreaterEqual(usage['incomplete_bytes'],before)
        store.recover()
        self.assertEqual(store.usage()['incomplete_bytes'],0)
        self.assertEqual(list(store.trash.iterdir()),[])
    def test_pending_archive_in_interrupted_cleanup_is_restored(self):
        self.catalog.current.archive_required=True
        identifier=self.record();store=self.catalog.current
        row=store.db.execute('SELECT relative FROM recordings WHERE id=?',(identifier,)).fetchone()
        folder=store.directory/row[0];os.rename(folder,store.trash/identifier)
        store.recover()
        self.assertTrue(folder.is_dir())
        self.assertEqual(store.status()['pending_archive'],1)
    def test_directory_change_retains_old_playback_and_filters(self):
        first=self.record()
        config=copy.deepcopy(self.config)
        config['previous']=self.catalog.status()['registered_roots']
        config['directory']='/srv/next-recordings'
        self.catalog.close();self.catalog=Catalog(config,root=self.root,wall=lambda:self.now)
        second=self.record()
        self.assertEqual({item['id'] for item in self.catalog.listing()['items']},{first,second})
        fd,_=self.catalog.open_audio(first);os.close(fd)
    def test_missing_history_is_not_recreated_as_empty_local_directory(self):
        self.record();config=copy.deepcopy(self.config)
        config['previous']=self.catalog.status()['registered_roots'];config['directory']='/srv/new-recordings'
        old=self.catalog.current.directory;self.catalog.close();old.rename(old.with_name('offline'))
        self.catalog=Catalog(config,root=self.root,wall=lambda:self.now)
        self.assertEqual(self.catalog.status()['missing_roots'],1)
        self.assertFalse(old.exists())
        with self.assertRaises(RecordingPaused):self.record()

class ConfigurationTest(unittest.TestCase):
    def test_strict_configuration_and_explicit_authorization(self):
        for changes in ({'enabled':True},{'enabled':1},{'directory':'/etc/shadow'},
                        {'directory':'/var/lib/../etc/x'},{'retention_days':-1},
                        {'limit_bytes':1},{'nfs_enabled':True}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):validate({**DEFAULTS,**changes})
        self.assertEqual(validate({**DEFAULTS,'retention_days':0})['retention_days'],0)
    def test_nfs_requires_explicit_source_and_nonoverlapping_paths_without_nas_io(self):
        config=validate({**DEFAULTS,'nfs_enabled':True,'nfs_source':'synthetic:/share'})
        self.assertTrue(config['nfs_enabled'])
        for change in ({'nfs_source':'bad'+chr(10)+'source'},{'nfs_source':7},
                       {'nfs_directory':DEFAULTS['directory']},
                       {'nfs_directory':DEFAULTS['directory']+'/hidden'},
                       {'directory':'/mnt/nas/dmr-recordings/local'}):
            with self.subTest(change=change),self.assertRaises(ValueError):validate({**config,**change})
        self.assertFalse(validate(DEFAULTS)['nfs_enabled'])
        self.assertFalse(validate({**DEFAULTS,'directory':'/mnt/nas'})['nfs_enabled'])

    def test_mountinfo_uses_longest_mount_and_unescapes_spaces(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'mountinfo'
            path.write_text('1 0 0:1 / / rw - overlay overlay rw\n2 1 0:2 / /mnt/a\\040b rw - nfs4 nas:/share rw\n')
            self.assertEqual(filesystem_type('/mnt/a b/recordings',path),'nfs4')
            with self.assertRaises(ValueError):require_local('/mnt/a b/recordings',path)
            self.assertEqual(filesystem_type('/var/lib/dmr-recordings',path),'overlay')
