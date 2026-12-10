# SPDX-License-Identifier: GPL-2.0-or-later
"""Strict, passive DMR framing for explicitly authorized offline recordings.

BPTC parity equations and QR schedule reference MMDVM-Host e7757d2,
Copyright Jonathan Naylor et al., GPL-2.0-or-later. This implementation
rejects damaged signaling instead of attempting error correction.
No privacy keys, decryption, sockets or forwarding operations.
"""
from dataclasses import dataclass
from functools import reduce
from operator import xor

_ROW = ((0,1,2,3,5,7,8), (1,2,3,4,6,8,9),
        (2,3,4,5,7,9,10), (0,1,2,4,6,7,10))
_COLUMN = ((0,1,3,5,6), (0,1,2,4,6,7),
           (0,1,2,3,5,7,8), (0,2,4,5,8))
_QR_BASIS = (627, 1253, 2505, 4578, 8631, 16670, 32847)
_QR = {reduce(xor, (b for n,b in enumerate(_QR_BASIS) if value>>n&1), 0): value<<1
       for value in range(128)}

def _bits(data):
    return [(byte>>shift)&1 for byte in data for shift in range(7,-1,-1)]

def _bytes(bits):
    return bytes(sum(bit<<(7-j) for j,bit in enumerate(bits[n:n+8]))
                 for n in range(0,len(bits),8))

def _parity_ok(word, size, groups):
    return all(word[size+n] == reduce(xor, (word[i] for i in indices))
               for n,indices in enumerate(groups))

def _multiply(a, b):
    result=0
    for _ in range(8):
        if b&1: result^=a
        a=(a<<1)^ (0x11d if a&0x80 else 0)
        b>>=1
    return result

def clear_lc(burst, terminator=False):
    """Return proven clear LC. Fail closed on parity, RS, vendor or privacy."""
    if not isinstance(burst,bytes) or len(burst)!=33:
        raise ValueError('Invalid DMR signaling length')
    bits=_bits(burst)
    raw=bits[:98]+bits[166:]
    code=[raw[(n*181)%196] for n in range(196)]
    if any(code[1:4]):
        raise ValueError('Unknown LC reserved bits')
    for row in range(9):
        if not _parity_ok(code[1+row*15:16+row*15],11,_ROW):
            raise ValueError('Damaged LC row')
    for column in range(15):
        if not _parity_ok(code[1+column:196:15],9,_COLUMN):
            raise ValueError('Damaged LC column')
    data=code[4:12]
    for row in range(1,9):data+=code[1+row*15:12+row*15]
    lc=_bytes(data)
    p=[0,0,0]
    for byte in lc[:9]:
        d=byte^p[2]
        p=[_multiply(64,d),p[0]^_multiply(56,d),p[1]^_multiply(14,d)]
    mask=0x99 if terminator else 0x96
    if lc[9:]!=bytes(value^mask for value in reversed(p)):
        raise ValueError('Damaged LC checksum')
    if lc[0] not in (0,3) or lc[1]!=0 or lc[2]&0x40:
        raise ValueError('Encrypted or unsupported voice signaling')
    return {'source':int.from_bytes(lc[6:9],'big'),
            'target':int.from_bytes(lc[3:6],'big'),
            'private':lc[0]==3}

def clear_emb(burst):
    """Check all QR bits exactly, then PI=0. No guessing on damaged EMB."""
    if not isinstance(burst,bytes) or len(burst)!=33:
        return False
    code=((burst[13]&15)<<12)|((burst[14]>>4)<<8)|((burst[18]&15)<<4)|(burst[19]>>4)
    value=_QR.get(code)
    return value is not None and not value&8

@dataclass(frozen=True)
class Packet:
    sequence:int
    source:int
    target:int
    slot:int
    private:bool
    stream:bytes
    kind:str
    voice_index:int
    burst:bytes

def parse(data):
    """Only the pinned Host/Gateway's exact 55-byte DMRD representation."""
    if not isinstance(data,bytes) or len(data)!=55 or data[:4]!=b'DMRD':
        raise ValueError('Unsupported DMR packet')
    flags=data[15]
    if flags&0x20:
        if flags&0x10:raise ValueError('Conflicting DMR sync flags')
        kind={0:'privacy',1:'header',2:'end'}.get(flags&15,'other')
        index=0
    elif flags&0x10:
        if flags&15:raise ValueError('Invalid voice sync index')
        kind='voice';index=0
    else:
        index=flags&15
        if index not in range(1,6):raise ValueError('Invalid voice index')
        kind='voice'
    source=int.from_bytes(data[5:8],'big');target=int.from_bytes(data[8:11],'big')
    if not source or not target or data[16:20]==bytes(4):
        raise ValueError('Unknown DMR stream identity')
    return Packet(data[4],source,target,2 if flags&128 else 1,bool(flags&64),
                  data[16:20],kind,index,data[20:53])
