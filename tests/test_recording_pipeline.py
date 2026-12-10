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
from test_recording_dmr import packet, FIXTURES

class WavSink:
    def __init__(self,root):
        self.root=root;self.finished=[];self.aborted=[]
    def start(self,p,direction,now):
        name='ts'+str(p.slot)+'-'+direction.lower()
        path=self.root/(name+'.wav')
        file=path.open('xb')
        audio=wave.open(file,'wb')
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000)
        return dict(path=path,file=file,audio=audio,metadata={
            'scope':'Synthetic isolated pipeline; not a real RF transmission',
            'source_id':p.source,'target_id':p.target,'slot':p.slot,
            'direction':direction,'private':p.private})
    def write(self,h,pcm):h['audio'].writeframesraw(pcm)
    def finish(self,h,meta):
        h['audio'].close();h['file'].close()
        h['metadata'].update(meta)
        h['path'].with_suffix('.json').write_text(json.dumps(h['metadata'],indent=2))
        self.finished.append(h)
    def abort(self,h,reason):
        h['audio'].close();h['file'].close();h['path'].unlink()
        self.aborted.append(reason)

@unittest.skipUnless(os.environ.get('DMR_CAPTURE_TEST')=='isolated' and os.environ.get('DMR_AUDIO_LIBRARY'),
                     'requires isolated network namespace, CAP_NET_RAW and native decoder')
class PipelineTest(unittest.TestCase):
    def test_two_slots_real_decoder_wav_metadata_and_no_duplicate(self):
        with tempfile.TemporaryDirectory(prefix='dmr-recording-pipeline-') as directory:
            root=Path(directory);sink=WavSink(root)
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
            self.assertEqual(len(sink.finished),2);self.assertEqual(sink.aborted,[])
            for h in sink.finished:
                with wave.open(str(h['path']),'rb') as audio:
                    self.assertEqual((audio.getnchannels(),audio.getsampwidth(),audio.getframerate(),audio.getnframes()),(1,2,8000,19200))
                    self.assertNotEqual(audio.readframes(19200),bytes(38400))
                meta=json.loads(h['path'].with_suffix('.json').read_text())
                self.assertEqual((meta['audio_seconds'],meta['packets'],meta['missing_packets']),(2.4,40,0))
            self.assertEqual({(h['metadata']['slot'],h['metadata']['direction']) for h in sink.finished},{(1,'RF'),(2,'NET')})
