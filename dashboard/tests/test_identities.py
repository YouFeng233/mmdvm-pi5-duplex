import csv
from pathlib import Path
import tempfile
import unittest
from dmr_dashboard.identities import IdentityLookup
from dmr_dashboard.update_ids import build_database

class IdentityTests(unittest.TestCase):
    def test_schema_names_countries_and_rejected_download_keeps_old(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "users.csv"
            with source.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["RADIO_ID","CALLSIGN","FIRST_NAME","LAST_NAME","CITY","STATE","COUNTRY"])
                writer.writerow([1000001,"TEST1","明","测试","Perth","WA","Australia"])
            target = root / "identities.sqlite"
            build_database(source, target, min_rows=1)
            lookup = IdentityLookup(target)
            self.assertEqual(lookup.get("1000001")["name"], "明 测试")
            self.assertEqual(lookup.get("1000001")["country"], "Australia")
            self.assertIsNone(lookup.get("1000002"))
            source.write_text("<html>temporary error</html>", encoding="utf-8")
            with self.assertRaises(ValueError):
                build_database(source, root / "rejected.sqlite", min_rows=1)
            self.assertEqual(lookup.get("1000001")["callsign"], "TEST1")

class IdentityBatchTests(unittest.TestCase):
    def database(self,path,callsign):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE identities(id INTEGER PRIMARY KEY,callsign TEXT,name TEXT,city TEXT,state TEXT,country TEXT)")
            db.execute("INSERT INTO identities VALUES(1000001,?,'Synthetic Name','Test City','Test State','Test Country')",(callsign,))

    def test_batch_lookup_reopens_replaced_database_and_bounds_requests(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'identities.sqlite';self.database(path,'TEST1')
            lookup=IdentityLookup(path)
            self.assertEqual(lookup.get_many([1000001,1000001,1000002])[1000001]['callsign'],'TEST1')
            self.assertEqual(lookup.get_many([True,0,-1,'1000001']),{})
            self.assertEqual(lookup.get_many(range(101)),{})
            replacement=Path(directory)/'new.sqlite';self.database(replacement,'TEST2')
            os.replace(replacement,path)
            self.assertEqual(lookup.get_many([1000001])[1000001]['callsign'],'TEST2')

    def test_missing_or_broken_batch_database_falls_back(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'ids.sqlite';lookup=IdentityLookup(path)
            self.assertEqual(lookup.get_many([1000001]),{})
            path.write_bytes(b'synthetic invalid database')
            self.assertEqual(lookup.get_many([1000001]),{})

if __name__ == "__main__":
    unittest.main()
