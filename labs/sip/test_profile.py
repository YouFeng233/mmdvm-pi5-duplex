# SPDX-License-Identifier: GPL-2.0-or-later
from contextlib import ExitStack
import time
from pathlib import Path
import peers
from subscriber import Subscriber
import peers as p,subscriber
from peers import Registrar
p.isolated()

with ExitStack() as stack:
 r=Registrar(stack)
 account=f"profile-v1\nisolated-test-fixture\n127.0.0.1\n{r.port}\nudp\ncustom-01\nradio\nlab.invalid\n".encode()
 s=Subscriber(stack,account=account,standby=True)
 def wait(cond):
    until=time.monotonic()+14
    while not cond():
        r.pump()
        if s.proc.poll() is None:s.pump()
        assert time.monotonic()<until,(s.events,s.proc.poll())
        time.sleep(.005)
 wait(lambda:"registered" in s.events)
 assert 'radio' in r.registered
 s.send('Q')
 wait(lambda:'radio' in r.released)
 print('custom username, auth ID, IPv4, non-default UDP port and domain accepted')
from contextlib import ExitStack
from pathlib import Path
import socket,time
import subscriber
from peers import isolated
from subscriber import Subscriber
isolated()

with ExitStack() as stack:
 sock=stack.enter_context(socket.socket())
 sock.bind(("127.0.0.1",0));sock.listen(1);sock.settimeout(10)
 account=f"profile-v1\nisolated-test-fixture\n127.0.0.1\n{sock.getsockname()[1]}\ntcp\ncustom-01\nradio\nlab.invalid\n".encode()
 s=Subscriber(stack,account=account,standby=True)
 peer=stack.enter_context(sock.accept()[0]);peer.settimeout(12)
 buf=b""
 for event in ("register","release"):
  while b"\r\n\r\n" not in buf:
   chunk=peer.recv(4096)
   assert chunk
   buf+=chunk
  msg,buf=buf.split(b"\r\n\r\n",1)
  lines=msg.decode().strip().split("\r\n")
  assert lines[0].startswith("REGISTER sip:127.0.0.1:") and "transport=tcp" in lines[0]
  h={k.lower():v.strip() for k,v in [l.split(":",1) for l in lines[1:]]}
  assert "SIP/2.0/TCP" in h["via"] and "custom-01@lab.invalid" in h["to"]
  reply=["SIP/2.0 200 OK"]+[k+": "+h[k.lower()] for k in ("Via","From","To","Call-ID","CSeq","Contact")]
  reply.extend(["Expires: "+("300" if event=="register" else "0"),"Content-Length: 0","",""])
  peer.sendall("\r\n".join(reply).encode())
  if event=="register":
   deadline=time.monotonic()+5
   while "registered" not in s.events:
    assert time.monotonic()<deadline
    s.pump(); time.sleep(.01)
   s.send("Q")
  else:assert "expires=0" in h["contact"] or h.get("expires")=="0"
 print("custom TCP registrar, SIP domain and shutdown verified")
