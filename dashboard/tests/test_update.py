import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from dmr_dashboard.identities import IdentityLookup
from dmr_dashboard import update_ids as updater

class Response(io.BytesIO):
    status=200

@unittest.skipUnless(os.name == 'posix', 'Atomic release pointer is a Linux deployment feature')
class UpdateTests(unittest.TestCase):
    def test_atomic_pair_failed_download_and_failed_promotion_preserve_old_release(self):
        original=updater.build_database
        csv=b'RADIO_ID,CALLSIGN,FIRST_NAME,LAST_NAME,CITY,STATE,COUNTRY\n1000001,TEST1,First,Last,Perth,WA,Australia\n'
        def build(source,destination,**kwargs):
            return original(source,destination,min_rows=1,**kwargs)
        with tempfile.TemporaryDirectory() as directory, patch.object(updater,'build_database',side_effect=build):
            root=Path(directory)
            with patch.object(updater.urllib.request,'urlopen',return_value=Response(csv)):
                result=updater.update(root,force=True)
            self.assertEqual(result['rows'],1)
            lookup=IdentityLookup(root/'current/identities.sqlite')
            self.assertEqual(lookup.get(1000001)['country'],'Australia')
            before=os.readlink(root/'current')
            with patch.object(updater.urllib.request,'urlopen',return_value=Response(b'<html>error</html>')):
                with self.assertRaises(ValueError):
                    updater.update(root,force=True)
            self.assertEqual(os.readlink(root/'current'),before)
            with patch.object(updater.urllib.request,'urlopen',return_value=Response(csv.replace(b'TEST1',b'TEST2'))), patch.object(updater.os,'replace',side_effect=OSError('simulated publication failure')):
                with self.assertRaises(OSError):
                    updater.update(root,force=True)
            self.assertEqual(os.readlink(root/'current'),before)
            self.assertEqual(lookup.get(1000001)['callsign'],'TEST1')
            self.assertIn(b'TEST1',(root/'current/users.csv').read_bytes())
            self.assertEqual(len(list(root.glob('release-*'))),1)
            with patch.object(updater.time,'time',return_value=result['updated']+3*86400-1), patch.object(updater.urllib.request,'urlopen',side_effect=AssertionError('fresh table must not download')):
                self.assertIn('skipped',updater.update(root))
            with patch.object(updater.time,'time',return_value=result['updated']+3*86400+1), patch.object(updater.urllib.request,'urlopen',return_value=Response(csv)):
                self.assertNotIn('skipped',updater.update(root))
            with patch.object(updater.urllib.request,'urlopen',return_value=Response(csv.replace(b'TEST1',b'TEST2'))):
                updater.update(root,force=True)
            self.assertNotEqual(os.readlink(root/'current'),before)
            self.assertEqual(lookup.get(1000001)['callsign'],'TEST2')
            self.assertIn(b'TEST2',(root/'current/users.csv').read_bytes())