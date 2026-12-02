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

if __name__ == "__main__":
    unittest.main()
