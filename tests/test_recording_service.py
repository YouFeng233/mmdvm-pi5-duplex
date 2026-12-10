import copy
import os
from pathlib import Path
import queue
import socket
import tempfile
import time
import unittest
from dmr_dashboard.recording_config import DEFAULTS
from dmr_dashboard.recording_catalog import Catalog
from dmr_dashboard.recording_service import Runtime
from dmr_dashboard.recording_capture import Capture
from dmr_dashboard.recording_audio import Decoder
from dmr_dashboard.recording_dmr import parse
from test_recording_dmr import packet,FIXTURES,FakeDecoder

def wait(predicate,seconds=5):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.01)
    raise AssertionError('Specific runtime did not reach expected state')

class RuntimeTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.config=copy.deepcopy(DEFAULTS);self.runtime=None
    def tearDown(self):
        if self.runtime:self.runtime.close()
        self.temp.cleanup()
    def catalog(self,enabled=False):
        self.config.update(enabled=enabled,retention_days=0,channels=[
            {'slot':1,'target':9,'private':False,'direction':'RF'},
            {'slot':2,'target':9,'private':False,'direction':'NET'}])
        return Catalog(self.config,root=self.root,wall=lambda:1700000000)
    def test_disabled_never_opens_raw_socket_or_allocates_decoder(self):
        def forbidden():raise AssertionError('Disabled recording must not capture')
        self.runtime=Runtime(self.catalog(),capture_factory=forbidden,decoder_factory=forbidden)
        self.runtime.start()
        self.assertTrue(self.runtime.status()['ready'])
        self.assertFalse(self.runtime.status()['capture_ready'])
        self.assertEqual(self.runtime.status()['active_writers'],0)
    def test_missing_decoder_fails_before_capture_readiness(self):
        def missing():raise OSError('synthetic missing vocoder')
        self.runtime=Runtime(self.catalog(True),decoder_factory=missing)
        with self.assertRaises(OSError):self.runtime.start()
        self.assertFalse(self.runtime.status()['ready'])
    def test_tap_failure_does_not_stop_local_playback_service(self):
        def missing():raise OSError('synthetic missing capture permission')
        self.runtime=Runtime(self.catalog(True),capture_factory=missing,decoder_factory=FakeDecoder)
        self.runtime.start()
        wait(lambda:self.runtime.status()['warning'])
        self.assertFalse(self.runtime.status()['ready'])
        self.assertEqual(self.runtime.listing()['items'],[])
    def test_foreign_archive_worker_blocks_power_status_without_harming_readiness(self):
        import fcntl
        catalog=self.catalog()
        self.runtime=Runtime(catalog)
        lease=catalog.root/'run/dmr-recording/archive.lock'
        fd=os.open(lease,os.O_RDWR|os.O_CREAT,0o600);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            self.runtime.start()
            wait(lambda:self.runtime.status()['archive_worker']['foreign_worker'])
            self.assertTrue(self.runtime.status()['ready']);self.assertTrue(self.runtime.status()['busy_io'])
            self.assertEqual(self.runtime.listing()['items'],[])
        finally:os.close(fd)
        wait(lambda:not self.runtime.status()['archive_worker']['busy'])
    def test_enabled_archive_failure_does_not_change_runtime_readiness_or_local_playback(self):
        self.config.update(nfs_enabled=True,nfs_source='synthetic:/unmounted')
        catalog=self.catalog()
        # Existing completed authorized recording; capture itself stays off.
        h=catalog.current.start(parse(packet()),'RF',0)
        catalog.current.write(h,bytes([1,0])*480);catalog.current.finish(h,{'ended_reason':'ptt_release'})
        self.runtime=Runtime(catalog);self.runtime.start()
        wait(lambda:self.runtime.status()['archive_worker']['failed']>=1)
        self.assertTrue(self.runtime.status()['ready'])
        self.assertEqual(self.runtime.status()['pending_archive'],1)
        fd,_=self.runtime.open_audio(h['id']);os.close(fd)

    @unittest.skipUnless(os.environ.get('DMR_CAPTURE_TEST')=='isolated' and os.environ.get('DMR_AUDIO_LIBRARY'),
                         'requires isolated network namespace and compiled decoder')
    def test_real_capture_worker_two_slots_persist_and_close_cleanly(self):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as host,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as gateway:
            host.bind(('127.0.0.1',0));gateway.bind(('127.0.0.1',0))
            host.settimeout(1);gateway.settimeout(1)
            hp=host.getsockname()[1];gp=gateway.getsockname()[1]
            self.runtime=Runtime(self.catalog(True),capture_factory=lambda:Capture(hp,gp),
                                 decoder_factory=lambda:Decoder(os.environ['DMR_AUDIO_LIBRARY']))
            self.runtime.start()
            wait(lambda:self.runtime.status()['ready'])
            def send(data,direction):
                source,target,port=(host,gateway,gp) if direction=='RF' else (gateway,host,hp)
                source.sendto(data,('127.0.0.1',port));self.assertEqual(target.recv(128),data)
            for slot,direction in ((1,'RF'),(2,'NET')):send(packet('header',slot=slot,seq=0),direction)
            frames=Path(os.environ['DMR_AUDIO_VECTORS']).read_bytes()
            for n in range(40):
                bits=''.join(format(x,'08b') for x in frames[n*27:n*27+27])
                burst=bytearray(int(bits[:108]+'0'*48+bits[108:],2).to_bytes(33,'big'))
                emb=bytes.fromhex(FIXTURES['emb']['16'])
                for index,mask in ((13,15),(14,240),(18,15),(19,240)):
                    burst[index]=(burst[index]&~mask)|(emb[index]&mask)
                for slot,direction in ((1,'RF'),(2,'NET')):
                    data=bytearray(packet(slot=slot,seq=n+1));data[20:53]=burst;send(bytes(data),direction)
            for slot,direction in ((1,'RF'),(2,'NET')):send(packet('end',slot=slot,seq=41),direction)
            wait(lambda:self.runtime.status()['recordings']==2)
            items=self.runtime.listing()['items']
            self.assertEqual({(item['slot'],item['direction'],item['audio_seconds']) for item in items},
                             {(1,'RF',2.4),(2,'NET',2.4)})
            self.assertEqual(self.runtime.status()['application_queue_drops'],0)
            self.assertEqual(self.runtime.frames.unfinished_tasks,0)
            for item in items:
                fd,size=self.runtime.open_audio(item['id']);os.close(fd);self.assertEqual(size,38444)
