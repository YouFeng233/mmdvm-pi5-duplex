"""NFS copy validation; these unit cases never fake a successful NFS mount."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.recording_store import RecordingStore,_json
from dmr_dashboard.recording_nfs import _request,archive,mounted_nfs
from test_recording_dmr import packet

class NFSCopyValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.store=RecordingStore(self.root/'recordings',self.root/'writes.lock',archive_required=True,wall=lambda:1700000000)
        handle=self.store.start(parse(packet()),'RF',0)
        self.store.write(handle,b'\1\0'*480);self.store.finish(handle,{'ended_reason':'ptt_release'})
        self.identifier=handle['id'];self.fd,_=self.store.open_audio(self.identifier)
        self.meta=json.loads(self.store.db.execute('SELECT metadata FROM recordings WHERE id=?',(self.identifier,)).fetchone()[0])
        self.destination='/var/lib/dmr-nfs-unmounted-'+uuid.uuid4().hex
        self.value={'format':1,'owner':self.store.owner,'id':self.identifier,'attempt':uuid.uuid4().hex,
                    'destination':self.destination,'mount_source':'nas:/synthetic',
                    'metadata':self.meta,'metadata_sha256':hashlib.sha256(_json(self.meta)).hexdigest()}
    def tearDown(self):
        os.close(self.fd);self.store.close();self.temp.cleanup()
    def test_local_filesystem_never_receives_archive_or_date_directory(self):
        self.assertFalse(Path(self.destination).exists())
        with self.assertRaises(ValueError):archive(self.value,self.fd)
        self.assertFalse(Path(self.destination).exists())
        self.assertEqual(self.store.status()['pending_archive'],1)
    def test_metadata_or_local_audio_changes_are_rejected_before_nas(self):
        bad=copy.deepcopy(self.value);bad['metadata']['target_id']=10
        with self.assertRaises(ValueError):_request(bad,self.fd)
        path=self.store.directory/self.store.db.execute('SELECT relative FROM recordings WHERE id=?',(self.identifier,)).fetchone()[0]/'audio.wav'
        with path.open('r+b') as f:f.seek(-1,os.SEEK_END);f.write(b'\xff')
        with self.assertRaises(ValueError):_request(self.value,self.fd)
    def test_read_write_or_hardlinked_local_source_is_rejected(self):
        path=self.store.directory/self.store.db.execute('SELECT relative FROM recordings WHERE id=?',(self.identifier,)).fetchone()[0]/'audio.wav'
        fd=os.open(path,os.O_RDWR)
        try:
            with self.assertRaises(ValueError):_request(self.value,fd)
        finally:os.close(fd)
        os.link(path,self.root/'another-link')
        with self.assertRaises(ValueError):_request(self.value,self.fd)
    def test_unknown_or_unfinished_metadata_never_qualifies(self):
        for key,value in (('state','writing'),('archive_required',False),('slot',True),('source_id',0),('wav_bytes',2**31)):
            candidate=copy.deepcopy(self.value);candidate['metadata'][key]=value
            candidate['metadata_sha256']=hashlib.sha256(_json(candidate['metadata'])).hexdigest()
            with self.subTest(key=key),self.assertRaises(ValueError):_request(candidate,self.fd)
    def test_immutable_metadata_prevents_redirecting_a_pending_recording(self):
        candidate=copy.deepcopy(self.value)
        candidate['metadata']['archive_target']={'directory':self.destination,'source':'original:/archive'}
        candidate['metadata_sha256']=hashlib.sha256(_json(candidate['metadata'])).hexdigest()
        with self.assertRaises(ValueError):_request(candidate,self.fd)
        candidate['mount_source']='original:/archive'
        self.assertEqual(_request(candidate,self.fd),_json(candidate['metadata']))

    def test_mount_source_and_nested_mount_are_verified(self):
        path=self.root/'mountinfo'
        original='1 0 0:1 / / rw - overlay overlay rw\n2 1 0:2 / /mnt/nfs\\040A rw - nfs4 nas:/export\\040name rw\n'
        path.write_text(original)
        self.assertEqual(mounted_nfs('/mnt/nfs A/store','nas:/export name',path)['id'],2)
        with self.assertRaises(ValueError):mounted_nfs('/mnt/nfs A/store','other:/export name',path)
        path.write_text(original+'3 2 0:3 / /mnt/nfs\\040A/store rw - ext4 /dev/test rw\n')
        with self.assertRaises(ValueError):mounted_nfs('/mnt/nfs A/store','nas:/export name',path)
