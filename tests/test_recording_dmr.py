import json
from pathlib import Path
import unittest
from dmr_dashboard.recording_dmr import clear_lc,clear_emb,parse
from dmr_dashboard.recording_segments import Segments

FIXTURES=json.loads((Path(__file__).parent.parent/'scripts/test-fixtures/recording-signals.json').read_text())['cases']
def burst(name):return bytes.fromhex(FIXTURES[name])
def packet(kind='voice',slot=1,seq=1,stream=1,target=9,source=1000001,private=False,embedded=16):
    flags=(128 if slot==2 else 0)|(64 if private else 0)
    if kind in ('header','end','privacy'):
        flags|={'header':33,'end':34,'privacy':32}[kind]
        key=('private' if private else 'group') if kind=='header' else ('private_end' if private else 'end')
        data=burst(key) if kind!='privacy' else bytes(33)
    else:
        flags|=16 if embedded is None else 1
        data=bytes(33) if embedded is None else bytes.fromhex(FIXTURES['emb'][str(embedded)])
    return (b'DMRD'+bytes([seq])+source.to_bytes(3,'big')+target.to_bytes(3,'big')+
            bytes(4)+bytes([flags])+stream.to_bytes(4,'big')+data+bytes(2))

class SignalTest(unittest.TestCase):
    def test_upstream_lc_and_private_signaling(self):
        self.assertEqual(clear_lc(burst('group')),dict(source=1000001,target=9,private=False))
        self.assertEqual(clear_lc(burst('end'),True),dict(source=1000001,target=9,private=False))
        self.assertEqual(clear_lc(burst('private')),dict(source=1000001,target=1000002,private=True))
        for name in ('encrypted','protected','vendor','unsupported_flco'):
            with self.subTest(name=name),self.assertRaises(ValueError):clear_lc(burst(name))
    def test_wrong_header_type_and_every_coded_bit_damage_rejected(self):
        with self.assertRaises(ValueError):clear_lc(burst('end'))
        frame=burst('group')
        for bit in list(range(98))+list(range(166,264)):
            if bit==0:continue # R(3) is deliberately unused by the standard.
            bad=bytearray(frame);bad[bit//8]^=1<<(7-bit%8)
            with self.subTest(bit=bit),self.assertRaises(ValueError):clear_lc(bytes(bad))
    def test_all_upstream_emb_codewords_and_one_bit_damage(self):
        for value,frame in FIXTURES['emb'].items():
            data=bytes.fromhex(frame)
            self.assertEqual(clear_emb(data),int(value)&8==0)
            # These 16 EMB bits span four burst nibbles.
            for bit in list(range(108,112))+list(range(112,116))+list(range(148,152))+list(range(152,156)):
                bad=bytearray(data);bad[bit//8]^=1<<(7-bit%8)
                self.assertFalse(clear_emb(bytes(bad)))
    def test_packet_parser_exact_length_and_known_flags(self):
        p=parse(packet(slot=2,private=True,target=1000002,seq=255))
        self.assertEqual((p.slot,p.target,p.source,p.private,p.sequence),(2,1000002,1000001,True,255))
        for data in (b'',packet()+b'x',packet()[:-1],packet(source=0),packet(stream=0)):
            with self.assertRaises(ValueError):parse(data)
        for flag in (0,6,15,17,48):
            data=bytearray(packet());data[15]=flag
            with self.assertRaises(ValueError):parse(bytes(data))

class FakeDecoder:
    instances=[]
    def __init__(self):
        self.closed=False;self.__class__.instances.append(self)
    def frame(self,air):
        assert not self.closed
        return b'\x01\x00'*160,dict(corrected_bits=0,erased=False)
    def close(self):self.closed=True

class Sink:
    def __init__(self):self.started=[];self.finished=[];self.aborted=[]
    def start(self,p,direction,now):
        handle=dict(packet=p,direction=direction,now=now,pcm=bytearray())
        self.started.append(handle);return handle
    def write(self,handle,pcm):handle['pcm'].extend(pcm)
    def finish(self,handle,meta):self.finished.append((handle,meta))
    def abort(self,handle,reason):self.aborted.append((handle,reason))

class SegmentTest(unittest.TestCase):
    def setUp(self):
        self.sink=Sink();FakeDecoder.instances=[]
        self.recorder=Segments(self.sink,[(1,9,False,'RF'),(2,9,False,'NET')],FakeDecoder)
    def send(self,kind='voice',direction='RF',now=.1,**kwargs):
        self.recorder.accept(packet(kind,**kwargs),direction,now)
    def start(self,**kwargs):
        self.send('header',now=0,seq=0,**kwargs)
        self.send(now=.1,seq=1,**kwargs)
    def test_default_off_and_no_late_entry(self):
        for rec in (Segments(self.sink,(),FakeDecoder),self.recorder):
            rec.accept(packet(),'RF',0)
        self.send('header',direction='NET',now=0)
        self.send(direction='NET',now=.1)
        self.assertEqual(self.sink.started,[])
    def test_ptt_duplicate_end_and_two_slots_separate(self):
        self.start()
        self.start(direction='NET',slot=2)
        self.send(seq=1) # duplicate
        self.send('end',now=.2,seq=2)
        self.send('end',now=.2,seq=2)
        self.send('end',direction='NET',slot=2,now=.3,seq=2)
        self.assertEqual(len(self.sink.finished),2)
        self.assertEqual([len(h['pcm']) for h,m in self.sink.finished],[960,960])
        self.assertEqual([h['packet'].slot for h,m in self.sink.finished],[1,2])
        self.assertTrue(all(d.closed for d in FakeDecoder.instances))
    def test_privacy_and_unknown_emb_abort_completed_output(self):
        for kind,args in [('privacy',{}),('voice',{'embedded':24})]:
            with self.subTest(kind=kind):
                self.setUp();self.start()
                self.send(kind,now=.2,seq=2,**args)
                self.send(now=.3,seq=3)
                self.assertEqual(len(self.sink.aborted),1)
                self.assertEqual(self.sink.finished,[])
                self.assertEqual(self.recorder.calls,{})
    def test_encrypted_or_damaged_header_never_starts(self):
        for name in ('encrypted','protected','vendor','unsupported_flco'):
            data=bytearray(packet('header'));data[20:53]=burst(name)
            self.recorder.accept(bytes(data),'RF',0)
            self.send(now=.1)
            self.assertEqual(self.sink.started,[])
    def test_header_identity_mismatch_is_rejected(self):
        self.send('header',target=10,now=0)
        self.send(target=10)
        self.assertEqual(self.sink.started,[])
        # Source mismatch still has an authorized target.
        self.send('header',source=1000002,now=0)
        self.send(source=1000002)
        self.assertEqual(self.sink.started,[])
    def test_missing_packets_silence_wrap_and_out_of_order(self):
        self.send('header',now=0)
        self.send(now=.1,seq=254)
        self.send(now=.2,seq=0) # 255 missing.
        self.send(now=.3,seq=255) # late.
        self.send('end',now=.4,seq=1)
        handle,meta=self.sink.finished[0]
        self.assertEqual(len(handle['pcm']),3*960)
        self.assertEqual(meta['missing_packets'],1)
        self.assertEqual(meta['audio_seconds'],.18)
    def test_large_gap_and_timeout_close_without_mixing(self):
        self.start()
        self.send(now=.2,seq=23)
        self.assertEqual(self.sink.finished[0][1]['ended_reason'],'packet_gap')
        self.setUp();self.start()
        self.recorder.expire(2)
        self.assertEqual(self.sink.finished[0][1]['ended_reason'],'timeout')
    def test_sink_failure_closes_decoder(self):
        self.send('header',now=0)
        def fail(*_):raise OSError('synthetic disk unavailable')
        self.sink.write=fail
        with self.assertRaises(OSError):self.send()
        self.assertTrue(FakeDecoder.instances[0].closed)
        self.assertEqual(self.sink.aborted[0][1],'recording_failure')
    def test_stop_provisional_header_and_active_call(self):
        self.send('header',now=0)
        self.recorder.close(.1)
        self.assertEqual(self.sink.finished,[])
        self.setUp();self.start();self.recorder.close(.2)
        self.assertEqual(self.sink.finished[0][1]['ended_reason'],'recorder_stopped')
    def test_private_and_channel_validation(self):
        rec=Segments(self.sink,[(1,1000002,True,'RF')],FakeDecoder)
        for n,kind in enumerate(('header','voice','end')):
            rec.accept(packet(kind,private=True,target=1000002,seq=n),'RF',n*.1)
        self.assertEqual(len(self.sink.finished),1)
        for entry in ((0,9,False,'RF'),(1,0,False,'RF'),(1,9,0,'RF'),(1,9,False,'ANY')):
            with self.assertRaises(ValueError):Segments(self.sink,[entry],FakeDecoder)
