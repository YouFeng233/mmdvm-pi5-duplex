"""Synthetic UDP -> receive-only tap -> PTT -> actual PCM/WAV, isolated only."""
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
import wave
from dmr_dashboard.recording_capture import Capture
from dmr_dashboard.recording_audio import Decoder
from dmr_dashboard.recording_segments import Segments
from dmr_dashboard.recording_store import RecordingStore
from test_recording_dmr import packet, FIXTURES

@unittest.skipUnless(os.environ.get('DMR_CAPTURE_TEST')=='isolated' and os.environ.get('DMR_AUDIO_LIBRARY'),
                     'requires isolated network namespace, CAP_NET_RAW and native decoder')
class PipelineTest(unittest.TestCase):
    def test_two_slots_real_decoder_wav_metadata_and_no_duplicate(self):
        with tempfile.TemporaryDirectory(prefix='dmr-recording-pipeline-') as directory:
            root=Path(directory);sink=RecordingStore(root/'recordings',root/'writes.lock',wall=lambda:1700000000)
            recorder=Segments(sink,[(1,9,False,'RF'),(2,9,False,'NET')],
                              lambda:Decoder(os.environ['DMR_AUDIO_LIBRARY']))
            frames=Path(os.environ['DMR_AUDIO_VECTORS']).read_bytes()
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as host,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as gateway:
                host.bind(('127.0.0.1',0));gateway.bind(('127.0.0.1',0))
                host.settimeout(1);gateway.settimeout(1)
                hp=host.getsockname()[1];gp=gateway.getsockname()[1]
                with Capture(hp,gp) as tap:
                    def send(data,direction,now):
                        sender,receiver,port=(host,gateway,gp) if direction=='RF' else (gateway,host,hp)
                        sender.sendto(data,('127.0.0.1',port))
                        self.assertEqual(receiver.recv(128),data)
                        captured=tap.receive()
                        self.assertEqual(captured,(data,direction))
                        recorder.accept(*captured,now)
                    for slot,direction in ((1,'RF'),(2,'NET')):
                        send(packet('header',slot=slot,seq=0),direction,0)
                    for n in range(40):
                        # Three independently encoded air frames per burst.
                        bits=''.join(format(x,'08b') for x in frames[n*27:n*27+27])
                        middle='0'*48
                        burst_bits=bits[:108]+middle+bits[108:]
                        voice=bytearray(int(burst_bits,2).to_bytes(33,'big'))
                        # Insert clear QR-validated EMB in its four nibbles.
                        emb=bytes.fromhex(FIXTURES['emb']['16'])
                        for index,mask in ((13,15),(14,240),(18,15),(19,240)):
                            voice[index]=(voice[index]&~mask)|(emb[index]&mask)
                        for slot,direction in ((1,'RF'),(2,'NET')):
                            data=bytearray(packet(slot=slot,seq=n+1))
                            data[20:53]=voice
                            send(bytes(data),direction,.06*(n+1))
                    for slot,direction in ((1,'RF'),(2,'NET')):
                        send(packet('end',slot=slot,seq=41),direction,2.46)
                    self.assertIsNone(tap.receive())
                    stats=tap.statistics()
                    if stats['available']:
                        self.assertEqual(stats['received_packets'],84)
                        self.assertEqual(stats['dropped_packets'],0)
            recorder.close(2.5)
            self.assertEqual(sink.status()['recordings'],2)
            self.assertEqual(sink.status()['active_writers'],0)
            self.assertEqual(list(sink.staging.iterdir()),[])
            items=sink.listing()['items']
            for item in items:
                fd,size=sink.open_audio(item['id'])
                with os.fdopen(fd,'rb') as file,wave.open(file,'rb') as audio:
                    self.assertEqual((audio.getnchannels(),audio.getsampwidth(),audio.getframerate(),audio.getnframes()),(1,2,8000,19200))
                    self.assertNotEqual(audio.readframes(19200),bytes(38400))
                    self.assertEqual(size,38444)
                self.assertEqual((item['audio_seconds'],item['missing_packets']),(2.4,0))
            self.assertEqual({(item['slot'],item['direction']) for item in items},{(1,'RF'),(2,'NET')})
            sink.close()
