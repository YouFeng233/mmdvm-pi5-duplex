import subprocess
import unittest
from unittest.mock import patch
from dmr_dashboard.masters import directory,measure,Masters

class MasterTests(unittest.TestCase):
    def test_directory_only_accepts_public_targets(self):
        rows=directory([{'id':5051,'country':'AU','address':'1.1.1.1'}, {'id':5052,'address':'192.168.1.1'}, {'id':5053,'address':'127.0.0.1'},{'id':5054,'address':'169.254.169.254'},{'id':'bad','address':'8.8.8.8'}])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['host'],'5051.master.brandmeister.network')
        with self.assertRaises(ValueError):directory([{'id':5051,'address':'10.0.0.1'}])
        with self.assertRaises(ValueError):measure({'address':'127.0.0.1'})

    def test_latency_and_no_reply_are_distinct(self):
        item={'id':5051,'address':'1.1.1.1'}
        with patch('dmr_dashboard.masters.subprocess.run',return_value=subprocess.CompletedProcess([],0,'rtt min/avg/max/mdev = 11.0/12.3/13.6/1.3 ms','')):
            self.assertEqual(measure(item)['latency_ms'],12.3)
        with patch('dmr_dashboard.masters.subprocess.run',return_value=subprocess.CompletedProcess([],1,'','')):
            result=measure(item);self.assertIsNone(result['latency_ms']);self.assertEqual(result['probe'],'no_reply')
        snapshot=Masters().snapshot();snapshot['masters'].clear()
        self.assertGreater(len(Masters().snapshot()['masters']),10)
