# SPDX-License-Identifier: GPL-2.0-or-later
"""Local voice link validation, using synthetic credentials only."""
import os
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from dmr_dashboard.sip_plan import PHONE,SECOND
from presets import Contacts
from voice_link import Settings, Wire, command


class Protocol(unittest.TestCase):
    def test_heartbeat_cannot_extend_handshake(self):
        a,b = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with a,b,patch("voice_link.monotonic",return_value=10) as clock:
            wire = Wire(a,Mock())
            for now in (10.2,10.7,11.3):
                clock.return_value = now
                b.send(struct.pack("!d",now)+b"K")
                self.assertEqual(list(wire.read()),[])
            clock.return_value = 11.5
            with self.assertRaises(TimeoutError):
                list(wire.read())

    def test_control_backpressure_does_not_skip_release(self):
        from linked_line import Link
        for failures in ([BlockingIOError(),None],[None,BrokenPipeError()]):
            link = Link.__new__(Link)
            link.phone = Mock()
            link.phone.send.side_effect = failures
            link.line = Mock()
            link.online = link.confirmed = True
            link.lease = None
            link.maintenance = None
            link.wire = Mock()
            with self.assertRaises(RuntimeError):
                link.drop()
            self.assertEqual([c.args[0] for c in link.phone.send.call_args_list],["X","H"])
            self.assertFalse(link.online or link.confirmed or link.wire)
            link.phone.proc.terminate.assert_called_once()
            link.line.publish.assert_called_once_with("offline")

    def test_maintenance_excludes_preset_until_native_idle(self):
        import fcntl
        from linked_line import Link
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"maintenance"
            path.touch()
            phone = Mock(events=[], samples=[])
            phone.contacts = Contacts([(SECOND,"0491570006"),(PHONE,"0491570156")], reserved=set())
            link = Link(Mock(runtime=Path(tmp),trial=False),phone)
            link.online = link.confirmed = True
            link.wire = Mock()
            link.wire.read.return_value = [bytes((80,0))]
            with path.open("rb") as fd, path.open("rb") as worker, patch(
                    "linked_line.maintenance_lock",return_value=fd.fileno()):
                link.maintenance = fd.fileno()
                link.step(True)
                phone.dial_preset.assert_called_once()
                link.wire.read.return_value = []
                for event in ("connected","blocked","ended","failed"):
                    phone.events.append(event)
                    link.step(True)
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(worker,fcntl.LOCK_EX|fcntl.LOCK_NB)
                phone.events.append("armed")
                link.step(True)
                fcntl.flock(worker,fcntl.LOCK_EX|fcntl.LOCK_NB)
                link.wire.read.return_value = [bytes((80,0))]
                link.step(True)
                self.assertIsNone(link.wire)
                phone.dial_preset.assert_called_once()

    def test_no_free_form_digits(self):
        phone = Mock()
        phone.contacts = Contacts([(SECOND,"0491570006"),(PHONE,"0491570156")], reserved=set())
        for data in (b"Q",b"0",b"D",b"P",b"P\x02",b"P\xff",b"P00",b"PH",b"H\n",b"V"+bytes(319),
                     b"V"+bytes(321),b"P0491570156",b"sip:radio@example.invalid"):
            with self.subTest(data=data[:5]), self.assertRaises(ValueError):
                command(phone,data)
        phone.send.assert_not_called()
        phone.dial_preset.assert_not_called()
        command(phone,b"P\x01")
        phone.dial_preset.assert_called_once_with(phone.contacts.aliases[PHONE])
        phone.contacts = None
        with self.assertRaises(ValueError):
            command(phone,b"P\x00")

    def test_mismatched_grant_or_mapping(self):
        endpoint = Settings.__new__(Settings)
        endpoint.trial = False
        endpoint.outgoing = True
        endpoint.tag = b"DV1"+bytes(32)
        raw = endpoint.hello([SECOND,PHONE])
        self.assertEqual(endpoint.decode(raw), {SECOND:"contact-0",PHONE:"contact-1"})
        for data in (endpoint.tag, b"BAD"+raw[3:],raw+b"\x00",raw+b"\x10",raw+b"\xff"):
            with self.assertRaises(ValueError):
                endpoint.decode(data)
        endpoint.outgoing = False
        with self.assertRaises(ValueError):
            endpoint.decode(raw)
        self.assertEqual(endpoint.decode(endpoint.tag),{})

    def test_receive_only_trial_has_a_bounded_grant(self):
        endpoint = Settings.__new__(Settings)
        endpoint.trial = True
        endpoint.outgoing = False
        endpoint.tag = b"DV1"+bytes(32)
        with patch("voice_link.monotonic",return_value=100):
            hello = endpoint.hello([],220)
            self.assertEqual(endpoint.grant(hello),({},220))
            with self.assertRaises(ValueError):
                endpoint.hello([PHONE],120)
            for value in (100,99,220.1,float("nan"),float("inf")):
                with self.assertRaises(ValueError):
                    endpoint.grant(endpoint.tag+struct.pack("!d",value))
            for data in (b"",endpoint.tag,hello+b"0",hello[:-1],b"BAD"+hello[3:]):
                with self.assertRaises(ValueError):
                    endpoint.grant(data)
        with patch("voice_link.monotonic",return_value=220):
            with self.assertRaises(ValueError):
                endpoint.grant(hello)

    def test_service_peer_ownership(self):
        with TemporaryDirectory() as tmp:
            auth = Settings.__new__(Settings)
            auth.peer = Path(tmp)
            auth.test = False
            sock = Mock()
            for uid in (0,os.geteuid(),os.geteuid()+1):
                sock.getsockopt.return_value = struct.pack("3i",23,uid,0)
                with self.assertRaises(ValueError):
                    auth.authenticate(sock)
            uid = os.geteuid()
            sock.getsockopt.return_value = struct.pack("3i",23,uid,0)
            with patch("voice_link.os.geteuid",return_value=uid+1):
                auth.authenticate(sock)
                auth.peer.chmod(0o777)
                with self.assertRaises(ValueError):
                    auth.authenticate(sock)

    def test_no_delayed_or_truncated_delivery(self):
        a,b = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with a,b:
            wire = Wire(a,Mock())
            for data in (b"A",struct.pack("!d",monotonic()-2)+b"E",
                         struct.pack("!d",monotonic())+b"V"+bytes(321)):
                b.send(data)
                with self.assertRaises(ValueError):
                    list(wire.read())
            wire.last = monotonic()-2
            with self.assertRaises(TimeoutError):
                list(wire.read())


if __name__ == "__main__":
    unittest.main()
