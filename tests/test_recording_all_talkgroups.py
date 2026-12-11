import copy
import tempfile
import unittest
from pathlib import Path
from dmr_dashboard.recording_config import DEFAULTS,validate,channel_authorized
from dmr_dashboard.recording_catalog import Catalog,RecordingPaused
from dmr_dashboard.recording_segments import Segments
from dmr_dashboard.recording_dmr import parse
from test_recording_dmr import Sink,FakeDecoder,packet,burst

ALL=[{'slot':s,'target':'*','private':False,'direction':d} for s in (1,2) for d in ('RF','NET')]

class AllTalkgroupsTest(unittest.TestCase):
    def test_explicit_group_wildcards_accept_full_target_range(self):
        config=validate({**DEFAULTS,'enabled':True,'channels':ALL})
        auth=frozenset((x['slot'],x['target'],x['private'],x['direction']) for x in config['channels'])
        for slot in (1,2):
            for direction in ('RF','NET'):
                for target in (1,9,91,46001,16777215):
                    self.assertTrue(channel_authorized(auth,(slot,target,False,direction)))
                    self.assertFalse(channel_authorized(auth,(slot,target,True,direction)))
        for invalid in ((True,9,False,'RF'),(1,True,False,'RF'),(1,0,False,'RF'),(1,2**24,False,'RF'),(1,9,False,'OTHER')):
            self.assertFalse(channel_authorized(auth,invalid))

    def test_private_wildcard_and_implicit_enable_are_rejected(self):
        for target in ('*',0,True,-1,'all'):
            with self.subTest(target=target),self.assertRaises(ValueError):
                validate({**DEFAULTS,'channels':[dict(slot=1,target=target,private=True,direction='RF')]})
        with self.assertRaises(ValueError):validate({**DEFAULTS,'enabled':True})
        self.assertEqual(validate(DEFAULTS)['channels'],[])

    def test_wildcard_scope_does_not_expand_slots_directions_or_private(self):
        auth={(1,'*',False,'RF')}
        self.assertTrue(channel_authorized(auth,(1,91,False,'RF')))
        for key in ((2,91,False,'RF'),(1,91,False,'NET'),(1,91,True,'RF')):
            self.assertFalse(channel_authorized(auth,key))

    def test_all_groups_full_ptt_no_duplicate_and_no_private_output(self):
        auth=[(x['slot'],x['target'],False,x['direction']) for x in ALL]
        sink=Sink();rec=Segments(sink,auth,FakeDecoder)
        for slot in (1,2):
            for direction in ('RF','NET'):
                for n,kind in enumerate(('header','voice','voice','end')):
                    seq=1 if kind=='voice' else n
                    rec.accept(packet(kind,slot=slot,seq=seq,stream=slot),'%s'%direction,n*.1)
        self.assertEqual(len(sink.finished),4)
        self.assertTrue(all(len(h['pcm'])==960 for h,_ in sink.finished))
        for n,kind in enumerate(('header','voice','end')):
            rec.accept(packet(kind,private=True,target=1000002,seq=n,stream=99),'RF',1+n*.1)
        self.assertEqual(len(sink.finished),4)

    def test_all_groups_still_reject_encrypted_protected_vendor_headers(self):
        for name in ('encrypted','protected','vendor','unsupported_flco'):
            with self.subTest(name=name):
                sink=Sink();rec=Segments(sink,[(1,'*',False,'RF')],FakeDecoder)
                data=bytearray(packet('header'));data[20:53]=burst(name)
                rec.accept(bytes(data),'RF',0);rec.accept(packet(),'RF',.1)
                self.assertEqual(sink.started,[])

    def test_catalog_gate_uses_same_group_only_policy_and_enabled_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog=Catalog({**DEFAULTS,'enabled':True,'channels':ALL},root=Path(tmp))
            try:
                h=catalog.start(parse(packet()),'RF',0);catalog.abort(h,'test')
                with self.assertRaises(RecordingPaused):catalog.start(parse(packet(private=True,target=1000002)),'RF',0)
                catalog.config['enabled']=False
                with self.assertRaises(RecordingPaused):catalog.start(parse(packet()),'RF',0)
            finally:catalog.close()
