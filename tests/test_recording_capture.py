import os
import socket
import unittest
from dmr_dashboard.recording_capture import Capture

@unittest.skipUnless(os.environ.get('DMR_CAPTURE_TEST')=='isolated',
                     'requires explicitly isolated network namespace and CAP_NET_RAW')
class CaptureTest(unittest.TestCase):
    def test_kernel_filter_one_copy_and_udp_forwarding_untouched(self):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as host,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as gateway:
            host.bind(('127.0.0.1',0));gateway.bind(('127.0.0.1',0))
            hp=host.getsockname()[1];gp=gateway.getsockname()[1]
            host.settimeout(1);gateway.settimeout(1)
            with Capture(hp,gp) as tap:
                rf=b'DMRD'+b'R'*51;net=b'DMRD'+b'N'*51
                host.sendto(rf,('127.0.0.1',gp))
                self.assertEqual(gateway.recv(128),rf)
                gateway.sendto(net,('127.0.0.1',hp))
                self.assertEqual(host.recv(128),net)
                result=[tap.receive(),tap.receive()]
                self.assertEqual(result,[(rf,'RF'),(net,'NET')])
                self.assertIsNone(tap.receive()) # No inbound duplicate.
                for bad in (b'RPTK'+b'x'*51,b'DMRD'+b'x'*50,b'DMRD'+b'x'*52):
                    host.sendto(bad,('127.0.0.1',gp))
                    self.assertEqual(gateway.recv(128),bad)
                self.assertIsNone(tap.receive())
                stats=tap.statistics()
                if stats['available']:
                    self.assertEqual(stats['received_packets'],2)
                    self.assertEqual(stats['dropped_packets'],0)
                else:
                    self.assertIsNone(stats['dropped_packets'])
                    print('Packet statistics unavailable under this emulator; not a zero-drop claim')
    def test_bounded_tap_drops_own_queue_without_blocking_original_udp(self):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as host,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as gateway:
            host.bind(('127.0.0.1',0));gateway.bind(('127.0.0.1',0))
            hp=host.getsockname()[1];gp=gateway.getsockname()[1]
            gateway.settimeout(1)
            with Capture(hp,gp) as tap:
                data=b'DMRD'+bytes(51)
                for _ in range(2000):
                    host.sendto(data,('127.0.0.1',gp))
                    self.assertEqual(gateway.recv(128),data)
                stats=tap.statistics()
                if stats['available']:self.assertGreater(stats['dropped_packets'],0)
                else:self.assertIsNone(stats['dropped_packets'])
    def test_invalid_ports_never_open_capture(self):
        for ports in ((1,2),(62031,62031),(True,62031),(62032,65536)):
            with self.assertRaises(ValueError):Capture(*ports)
