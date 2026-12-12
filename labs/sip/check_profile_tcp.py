# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise TCP profile dialing and 302 refusal with only a loopback server."""
from contextlib import ExitStack
from time import monotonic, sleep
import socket

from check_profile_bridge import Challenge, headers, profile, reply
from peers import LOCAL, isolated
from presets import Contacts
from subscriber import Subscriber


def run():
    isolated()
    with ExitStack() as stack:
        listener = stack.enter_context(socket.socket())
        listener.bind((LOCAL,0))
        listener.listen(1)
        listener.settimeout(12)
        port = listener.getsockname()[1]
        cred = profile(port,"tcp")
        book = Contacts([(16000001,"0491570006")],reserved=set())
        for account,allow in [(cred,False),(cred+book.provision(),True)]:
            try:
                Subscriber(stack,account=account,standby=True,contacts=book,profile_bridge=allow)
            except ValueError:
                continue
            raise AssertionError("Unexpected dial access")
        s = Subscriber(stack,account=cred,standby=True,contacts=book,profile_bridge=True)
        peer = stack.enter_context(listener.accept()[0])
        peer.settimeout(10)
        buf = b""

        def read():
            nonlocal buf
            while b"\r\n\r\n" not in buf:
                data = peer.recv(8192)
                assert data
                buf = (buf+data).lstrip(b"\r\n")
            head,buf = buf.split(b"\r\n\r\n",1)
            request,*lines = head.decode().split("\r\n")
            hdr = headers(lines)
            assert "SIP/2.0/TCP" in hdr["via"]
            n = int(hdr["content-length"])
            while len(buf)<n:
                data = peer.recv(8192)
                assert data
                buf += data
            buf = buf[n:]
            return request,hdr

        def wait(event):
            deadline = monotonic()+6
            while event not in s.events:
                assert monotonic()<deadline, s.events
                s.pump()
                sleep(.005)
            s.events.remove(event)

        def register(ttl):
            request,h = read()
            assert request.startswith(f"REGISTER sip:{LOCAL}:{port};transport=tcp ")
            assert "sip:radio@voice.invalid" in h["to"]
            if not ttl:
                assert "expires=0" in h["contact"] or h.get("expires")=="0"
            peer.sendall(reply("200 OK",h,["Contact: "+h["contact"],f"Expires: {ttl}"]))

        register(300)
        wait("registered")
        s.dial_preset("contact-0")
        wait("blocked")
        s.send("E")
        wait("armed")
        s.ctl.send(b"P\x01")
        wait("blocked")
        s.dial_preset("contact-0")
        challenge = Challenge()
        result = challenge.invite(*read())
        assert result
        peer.sendall(result)
        assert read()[0].startswith("ACK ")
        request,h = read()
        assert challenge.invite(request,h) is None
        assert len(challenge.authenticated)==1
        peer.sendall(reply("302 Moved Temporarily",h,[
            f"Contact: <sip:0491570156@{LOCAL}:{port};transport=tcp>"]))
        assert read()[0].startswith("ACK ")
        wait("ended")
        s.dial_preset("contact-0")
        wait("blocked")
        s.send("Q")
        register(0)
        print("TCP: INVITE digest verified, 302 refused, invalid and unarmed selections blocked")


if __name__=="__main__":
    run()
