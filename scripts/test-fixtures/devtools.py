"""Minimal Chrome DevTools client for isolated UI verification."""
import base64,json,secrets,socket,struct
from urllib.parse import urlsplit

class Devtools:
    def __init__(self,url):
        u=urlsplit(url); self.sock=socket.create_connection((u.hostname,u.port),timeout=60);self.counter=0
        key=base64.b64encode(secrets.token_bytes(16)).decode()
        request=f'GET {u.path} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n'
        self.sock.sendall(request.encode()); header=b''
        while not header.endswith(b'\r\n\r\n'):header+=self.sock.recv(1)
        assert b' 101 ' in header.split(b'\r\n',1)[0],header[:200]
    def read(self,n):
        data=b''
        while len(data)<n:
            part=self.sock.recv(n-len(data))
            if not part:raise EOFError('Devtools socket closed')
            data+=part
        return data
    def send(self,obj):
        data=json.dumps(obj).encode();mask=secrets.token_bytes(4);n=len(data)
        header=bytes([0x81,0x80|n]) if n<126 else (bytes([0x81,0xfe])+struct.pack('!H',n) if n<65536 else bytes([0x81,0xff])+struct.pack('!Q',n))
        self.sock.sendall(header+mask+bytes(b^mask[i%4] for i,b in enumerate(data)))
    def call(self,method,params=None):
        self.counter+=1; wanted=self.counter
        self.send({'id':wanted,'method':method,'params':params or {}})
        while True:
            a,b=self.read(2);n=b&127
            if n==126:n=struct.unpack('!H',self.read(2))[0]
            elif n==127:n=struct.unpack('!Q',self.read(8))[0]
            mask=self.read(4) if b&128 else None; data=self.read(n)
            if mask:data=bytes(v^mask[i%4] for i,v in enumerate(data))
            if a&15==8:raise EOFError('Devtools closed')
            if a&15!=1:continue
            value=json.loads(data)
            if value.get('id')==wanted:
                if 'error' in value:raise RuntimeError(str(value['error']))
                return value.get('result',{})
    def evaluate(self,expression):
        r=self.call('Runtime.evaluate',{'expression':expression,'awaitPromise':True,'returnByValue':True})
        if 'exceptionDetails' in r:raise RuntimeError(str(r['exceptionDetails']))
        return r.get('result',{}).get('value')
    def close(self):self.sock.close()
