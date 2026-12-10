# SPDX-License-Identifier: GPL-2.0-or-later
"""Receive-only loopback packet tap; never proxy or send radio traffic."""
import ctypes
import errno
import socket
import struct

_ETH_P_IP=0x0800
_PACKET_OUTGOING=4
_SOL_PACKET=263
_PACKET_STATISTICS=6
_SO_ATTACH_FILTER=26

class _Filter(ctypes.Structure):
    _fields_=[('code',ctypes.c_ushort),('jt',ctypes.c_ubyte),
              ('jf',ctypes.c_ubyte),('k',ctypes.c_uint32)]

class _Program(ctypes.Structure):
    _fields_=[('length',ctypes.c_ushort),('instructions',ctypes.POINTER(_Filter))]

def _instructions(host_port,gateway_port):
    code=[]
    checks=[]
    def check(load,offset,value):
        code.append([load,0,0,offset])
        checks.append(len(code));code.append([0x15,0,0,value])
    check(0x20,0xfffff004,_PACKET_OUTGOING) # SKF_AD_PKTTYPE: discard lo receive duplicate.
    check(0x28,12,_ETH_P_IP)
    check(0x30,14,0x45) # IPv4, no options.
    code.append([0x28,0,0,20]);code.append([0x54,0,0,0x3fff])
    checks.append(len(code));code.append([0x15,0,0,0]) # No fragments.
    check(0x30,23,17) # UDP only.
    check(0x20,26,0x7f000001)
    check(0x20,30,0x7f000001)
    check(0x28,16,83) # 20 IPv4 + 8 UDP + 55 DMRD.
    code.append([0x20,0,0,34])
    code.append([0x15,1,0,(host_port<<16)|gateway_port])
    checks.append(len(code));code.append([0x15,0,0,(gateway_port<<16)|host_port])
    check(0x28,38,63)
    check(0x20,42,0x444d5244) # DMRD, no configuration/authentication packets.
    code.append([0x06,0,0,97]) # Copy exactly one Ethernet + IP + UDP + DMRD.
    drop=len(code);code.append([0x06,0,0,0])
    for index in checks:code[index][2]=drop-index-1
    return code

class Capture:
    """Requires CAP_NET_RAW; default recording must be checked before opening.

    Fixed interface lo, fixed IPv4 source/destination 127.0.0.1. The kernel
    rejects unrelated traffic before userspace, including the second copy of
    a loopback packet. This object has no transmit method.
    """
    def __init__(self,host_port=62032,gateway_port=62031):
        if (type(host_port) is not int or type(gateway_port) is not int
            or not 1024<=host_port<=65535 or not 1024<=gateway_port<=65535
            or host_port==gateway_port):
            raise ValueError('Invalid local Host/Gateway recording ports')
        self.host_port=host_port;self.gateway_port=gateway_port
        # Outgoing packet hooks require ETH_P_ALL; the attached kernel filter
        # then narrows this to the exact IPv4/UDP/DMRD loopback stream.
        self.socket=socket.socket(socket.AF_PACKET,socket.SOCK_RAW,socket.htons(0x0003))
        try:
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,65536)
            self.socket.bind(('lo',0))
            entries=_instructions(host_port,gateway_port)
            array=(_Filter*len(entries))(*(_Filter(*entry) for entry in entries))
            program=_Program(len(entries),array)
            self.socket.setsockopt(socket.SOL_SOCKET,_SO_ATTACH_FILTER,bytes(program))
            self.socket.settimeout(.25)
        except BaseException:
            self.socket.close()
            raise

    def receive(self):
        try:data,address=self.socket.recvfrom(128)
        except socket.timeout:return None
        # Defense in depth if the capture implementation or link layout changes.
        if (address[0]!='lo' or address[2]!=_PACKET_OUTGOING or len(data)!=97
            or data[12:14]!=b'\x08\x00' or data[14]!=0x45
            or data[23]!=17 or data[26:34]!=b'\x7f\x00\x00\x01'*2
            or data[42:46]!=b'DMRD'):
            return None
        source,target=struct.unpack('!HH',data[34:38])
        if (source,target)==(self.host_port,self.gateway_port):direction='RF'
        elif (source,target)==(self.gateway_port,self.host_port):direction='NET'
        else:return None
        return data[42:97],direction

    def statistics(self):
        try:
            received,dropped=struct.unpack('II',self.socket.getsockopt(_SOL_PACKET,_PACKET_STATISTICS,8))
        except OSError as error:
            if error.errno not in (errno.ENOPROTOOPT,errno.EOPNOTSUPP):raise
            # QEMU user-mode emulation does not implement this getsockopt.
            # Unknown counters must never be reported as zero drops.
            return dict(available=False,received_packets=None,dropped_packets=None)
        return dict(available=True,received_packets=received,dropped_packets=dropped)

    def close(self):self.socket.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
