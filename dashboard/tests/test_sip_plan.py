import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from dmr_dashboard import sip_plan as p
from dmr_dashboard.sip_panel import presets,ALIASES


class PlanTest(unittest.TestCase):
    def test_no_holes_no_overlaps(self):
        rows = p.describe()["rows"]
        self.assertEqual([v for r in rows for v in range(r["first"],r["last"]+1)],
                         list(range(16000000,16001000)))
        self.assertFalse(p.local(15999999) or p.local(16001000))
        self.assertTrue(all(p.local(n) for n in range(16000000,16001000)))
        names = [r["name"] for r in rows if r["name"]]
        self.assertEqual(len(set(names)),len(names))
        self.assertTrue(all(len(n)<=16 and n.isascii() for n in names))

    def test_permanent_assignments(self):
        self.assertEqual((p.END_ALL,p.HANGUP,p.DECLINE,p.REPLY,p.RING_GROUP),
                         (16000099,16000098,16000097,16000096,16000095))
        self.assertEqual(p.PRESETS,tuple(range(16000001,16000017)))
        self.assertEqual(ALIASES,tuple(map(str,p.PRESETS)))
        rows = {r["first"]:r for r in p.describe()["rows"]}
        self.assertEqual([rows[n]["kind"] for n in range(16000095,16000100)],["TG","PC","PC","PC","PC"])
        for n,alias in enumerate(p.PRESETS,1):
            self.assertEqual(rows[alias]["preset"],n)
        self.assertEqual([rows[n]["name"] for n in (16000121,16000122)],["SIP Ext 21","SIP Ext 22"])
        self.assertNotIn(p.REPLY,p.PRESETS)

    def test_only_assigned_presets_can_be_saved(self):
        with TemporaryDirectory() as d:
            for index,key in enumerate(ALIASES):
                stored = presets(Path(d),{"id":key,"number":f"049157{index:04d}"})
            self.assertEqual(len(stored),16)
            self.assertTrue(all(v and len(v)==4 for v in presets(Path(d)).values()))
            for value in (16000000,16000017,16000049,16000095,16000096,16000099,16000117,
                          16000121,16000999,16001000):
                with self.assertRaises(ValueError):
                    presets(Path(d),{"id":str(value),"number":"0491570156"})

    def test_clean_reassignment(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            old = root/"sip-presets.json"
            old.write_text('{"16000004":"0491570156"}')
            self.assertFalse(any(presets(root).values()))
            book = presets(root,{"id":"16000002","number":"0491570006"})
            self.assertEqual(book["16000002"],"0006")
            self.assertIsNone(book["16000004"])
            self.assertTrue(old.exists())
