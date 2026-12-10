# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local read-only recording RPC with credential and FD validation."""
import array
import json
import os
from pathlib import Path
import pwd
import socket
import socketserver
import stat
import struct
from . import update_bundle as bundles

SOCKET='/run/dmr-recording/service.sock'
def recorder_uid():return pwd.getpwnam('dmr-recorder').pw_uid

def request(operation,filters=None,*,socket_path=SOCKET,expected_uid=None):
    if operation not in ('status','list','audio'):raise ValueError('Unknown recording read operation')
    expected_uid=recorder_uid() if expected_uid is None else expected_uid
    received=[]
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(3)
            try:client.connect(str(socket_path))
            except FileNotFoundError:
                # A removed daemon socket is an outage, not a missing WAV.
                raise ConnectionError('Recording service socket is unavailable') from None
            _,uid,_=struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid!=expected_uid:raise ValueError('Recording service identity changed')
            body=json.dumps({'operation':operation,'filters':filters or {}},allow_nan=False).encode()+b'\n'
            if len(body)>8192:raise ValueError('Recording request too large')
            client.sendall(body);client.shutdown(socket.SHUT_WR)
            data,ancillary,flags,_=client.recvmsg(65537,socket.CMSG_SPACE(4))
            for level,kind,value in ancillary:
                if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                    descriptors=array.array('i');descriptors.frombytes(value[:len(value)-len(value)%descriptors.itemsize])
                    received.extend(descriptors)
            if flags&(socket.MSG_CTRUNC|socket.MSG_TRUNC):raise ValueError('Incomplete recording response')
            while b'\n' not in data and len(data)<=65536:
                part=client.recv(8192)
                if not part:break
                data+=part
            if not data.endswith(b'\n') or len(data)>65536:raise ValueError('Invalid recording response')
            result=bundles._json(data)
            if not isinstance(result,dict):raise OSError('Invalid recording service response')
            if result.get('ok') is not True:
                if result.get('error')=='not_found':raise FileNotFoundError('Recording unavailable')
                if result.get('error')=='invalid':raise ValueError('Invalid recording query')
                raise OSError('Recording service is unavailable')
            if operation!='audio':
                if received:raise ValueError('Unexpected recording descriptor')
                return result
            if len(received)!=1 or type(result.get('bytes')) is not int or not 44<result['bytes']<=4800044:
                raise ValueError('Invalid recording audio response')
            fd=received[0];info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size!=result['bytes'] or info.st_uid!=expected_uid:
                raise ValueError('Invalid recording audio descriptor')
            os.set_inheritable(fd,False)
            received.clear()
            return fd,result['bytes']
    finally:
        for fd in received:os.close(fd)

class Server(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):
    daemon_threads=True
    block_on_close=False
    request_queue_size=4
    def __init__(self,path,backend,allowed_uids):
        import threading
        self.backend=backend;self.allowed_uids=frozenset(allowed_uids)
        self.slots=threading.BoundedSemaphore(4)
        super().__init__(str(path),Handler)
        os.chmod(path,0o660)
    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request);return
        try:super().process_request(request,address)
        except BaseException:self.slots.release();raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self.slots.release()

class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(2);fd=None
        try:
            _,uid,_=struct.unpack('3i',self.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid not in self.server.allowed_uids:return
            data=b''
            while b'\n' not in data and len(data)<=8192:
                part=self.request.recv(4096)
                if not part:break
                data+=part
            if not data.endswith(b'\n') or len(data)>8192:raise ValueError('Invalid recording request')
            message=bundles._json(data)
            if not isinstance(message,dict) or set(message)!={'operation','filters'} or not isinstance(message['filters'],dict):
                raise ValueError('Invalid recording request')
            operation=message['operation'];filters=message['filters']
            if operation=='status' and filters=={}:result=self.server.backend.status()
            elif operation=='list':result=self.server.backend.listing(**filters)
            elif operation=='audio' and set(filters)=={'id'}:
                fd,size=self.server.backend.open_audio(filters['id']);result={'bytes':size}
            else:raise ValueError('Unknown recording operation')
            payload=json.dumps({'ok':True,**result},ensure_ascii=False,allow_nan=False).encode()+b'\n'
            if len(payload)>65536:raise ValueError('Recording response too large')
            ancillary=[] if fd is None else [(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[fd]))]
            sent=self.request.sendmsg([payload],ancillary)
            if sent<len(payload):self.request.sendall(payload[sent:])
        except (OSError,ValueError,TypeError,KeyError) as error:
            code='not_found' if isinstance(error,FileNotFoundError) else 'invalid' if isinstance(error,(ValueError,TypeError,KeyError)) else 'unavailable'
            try:self.request.sendall(json.dumps({'ok':False,'error':code}).encode()+b'\n')
            except OSError:pass
        finally:
            if fd is not None:os.close(fd)
