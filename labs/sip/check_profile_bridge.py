# SPDX-License-Identifier: GPL-2.0-or-later
"""Non-routing SIP fixture: fixed loopback peers and synthetic credentials only."""
import re
import secrets

from peers import LOCAL, Registrar, digest, isolated


def profile(port, transport="udp"):
    return (f"profile-v1\nisolated-test-fixture\n{LOCAL}\n{port}\n{transport}\n"
            "radio\nline-auth\nvoice.invalid\n").encode("ascii")


def headers(lines):
    return {k.lower(): v.strip() for k,v in
            (line.split(":",1) for line in lines if ":" in line)}


def reply(status,hdr,extra):
    lines = [f"{key}: {hdr[key.lower()]}" for key in ("Via","From","To","Call-ID","CSeq")]
    if ";tag=" not in lines[2]:
        lines[2] += ";tag=labproxy"
    return "\r\n".join(["SIP/2.0 "+status,*lines,*extra,"Content-Length: 0","",""]).encode()


class Challenge:
    def __init__(self):
        self.nonce = secrets.token_hex(16)
        self.challenged = set()
        self.authenticated = set()

    def invite(self,request,hdr):
        assert request == "INVITE sip:0491570006@voice.invalid SIP/2.0", request
        assert "sip:radio@voice.invalid" in hdr["from"]
        call = hdr["call-id"]
        if "proxy-authorization" not in hdr:
            self.challenged.add(call)
            return reply("407 Proxy Authentication Required",hdr,[
                'Proxy-Authenticate: Digest realm="proxy.invalid", nonce="' +
                self.nonce + '", algorithm=MD5, qop="auth"'])
        assert call in self.challenged
        fields = {k:v.strip('"') for k,v in re.findall(
            r'(\w+)=("[^"]+"|[^, ]+)',hdr["proxy-authorization"])}
        assert fields["realm"]=="proxy.invalid" and fields["username"]=="line-auth"
        assert fields["nonce"]==self.nonce and fields["qop"]=="auth"
        assert fields["uri"]==request.split()[1]
        a1 = digest("line-auth:proxy.invalid:isolated-test-fixture")
        a2 = digest("INVITE:"+fields["uri"])
        expected = digest(":".join([a1,self.nonce,fields["nc"],fields["cnonce"],"auth",a2]))
        assert secrets.compare_digest(expected,fields["response"])
        self.authenticated.add(call)
        return None


class LoopbackProxy(Registrar):
    users = {"mobile","line-auth"}

    def __init__(self,stack):
        isolated()
        super().__init__(stack,15066)
        self.challenge = Challenge()
        self.dialog = None
        self.transfer_status = None

    def transfer(self):
        # The simulated phone asks the connected line to call another contact.
        # Use the existing call's tags. Never route outside this test namespace.
        h = self.dialog
        assert h and h["call-id"] in self.challenge.authenticated
        msg = "\r\n".join([
            f"REFER sip:radio@{LOCAL}:5060 SIP/2.0",
            f"Via: SIP/2.0/UDP {LOCAL}:{self.port};branch=z9hG4bK-transfer-test;rport",
            "Max-Forwards: 1", "From: "+h["to"], "To: "+h["from"],
            "Call-ID: "+h["call-id"], "CSeq: 1 REFER",
            f"Contact: <sip:mobile@{LOCAL}:15062>",
            f"Refer-To: <sip:0491570156@{LOCAL}:15062>",
            "Content-Length: 0","",""])
        self.sock.sendto(msg.encode(),(LOCAL,5060))

    def other(self,data,addr):
        # The simulated phone always calls port 15066. The profile subscriber
        # uses port 5060. Never forward to an address found in a SIP message.
        assert addr[0]==LOCAL and addr[1] in (15062,5060)
        head,body = data.split(b"\r\n\r\n",1)
        request,*lines = head.decode("ascii").split("\r\n")
        h = headers(lines)
        if addr[1]==15062 and request.startswith("SIP/2.0 200 ") and h["cseq"].endswith(" INVITE"):
            self.dialog = h
        if addr[1]==5060 and h["cseq"]=="1 REFER" and request.startswith("SIP/2.0 "):
            assert h["call-id"]==self.dialog["call-id"]
            self.transfer_status = int(request.split()[1])
            return
        if addr[1]==5060 and request.startswith("INVITE "):
            denied = self.challenge.invite(request,h)
            if denied:
                self.sock.sendto(denied,addr)
                return
        if request.startswith("ACK ") and ";tag=labproxy" in h["to"]:
            return
        # Strip the proxy hop and its credentials before sending to the peer.
        lines = [line for line in lines if not line.lower().startswith(
            ("route:","proxy-authorization:","authorization:"))]
        packet = "\r\n".join([request,*lines,"",""]).encode()+body
        self.sock.sendto(packet,(LOCAL,15062 if addr[1]==5060 else 5060))


if __name__=="__main__":
    from check_service import run
    run(profile_test=True)
