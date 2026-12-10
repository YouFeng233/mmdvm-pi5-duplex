# SPDX-License-Identifier: GPL-2.0-or-later
"""Single isolated NFS copy. No database, capture, forwarding or mount commands."""
import argparse
import ctypes
from datetime import datetime,timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
from .recording_config import directory,archive_target
from .recording_store import _json
from .update_bundle import _json as decode_json

_ID=re.compile(r'[0-9a-f]{32}')
_SHA=re.compile(r'[0-9a-f]{64}')
_MAX_WAV=4_800_044
_FLAGS=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC

def mounted_nfs(path,source,mountinfo=Path('/proc/self/mountinfo')):
    """Read only proc metadata first; never stat an unverified NAS path."""
    path=Path(directory(path));best=None
    def unescape(value):
        return re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),value)
    for line in Path(mountinfo).read_text().splitlines():
        before,after=line.split(' - ',1);fields=before.split();tail=after.split()
        mount=Path(unescape(fields[4]))
        if path==mount or mount in path.parents:
            item={'id':int(fields[0]),'mount':str(mount),'kind':tail[0],'source':unescape(tail[1])}
            if best is None or len(mount.parts)>len(Path(best['mount']).parts):best=item
    if best is None or best['id']<=0 or best['kind'] not in ('nfs','nfs4') or best['source']!=source:
        raise ValueError('NFS mount is absent or its source changed')
    return best

def _mount_id(fd):
    values=dict(line.split(':',1) for line in Path('/proc/self/fdinfo/'+str(fd)).read_text().splitlines() if ':' in line)
    return int(values['mnt_id'].strip())

def _nfs_fd(fd,expected):
    # Linux ARM64 and amd64 statfs start with native-long f_type. Use an
    # oversized buffer, not a guessed full ABI layout.
    libc=ctypes.CDLL(None,use_errno=True)
    function=libc.fstatfs;function.argtypes=[ctypes.c_int,ctypes.c_void_p];function.restype=ctypes.c_int
    buffer=ctypes.create_string_buffer(256)
    if function(fd,buffer):raise OSError(ctypes.get_errno(),'NFS filesystem query failed')
    if ctypes.c_long.from_buffer(buffer).value&0xffffffff!=0x6969 or _mount_id(fd)!=expected:
        raise ValueError('Archive descriptor does not refer to the verified NFS mount')

def _open_directory(path):
    descriptor=os.open('/',_FLAGS)
    try:
        for part in Path(path).parts[1:]:
            next_fd=os.open(part,_FLAGS,dir_fd=descriptor)
            os.close(descriptor);descriptor=next_fd
        return descriptor
    except BaseException:os.close(descriptor);raise

def _digest(fd,size):
    digest=hashlib.sha256();offset=0
    while offset<size:
        data=os.pread(fd,min(65536,size-offset),offset)
        if not data:raise ValueError('Incomplete archive data')
        digest.update(data);offset+=len(data)
    return digest.hexdigest()

def _request(value,audio_fd):
    if not isinstance(value,dict) or set(value)!={'format','owner','id','attempt','destination','mount_source','metadata','metadata_sha256'}:
        raise ValueError('Invalid archive request')
    if type(value['format']) is not int or value['format']!=1:raise ValueError('Unknown archive protocol')
    for name in ('owner','id','attempt'):
        if not isinstance(value[name],str) or not _ID.fullmatch(value[name]):raise ValueError('Invalid archive identity')
    directory(value['destination'])
    source=value['mount_source']
    if not isinstance(source,str) or not 0<len(source)<=1024 or any(ord(c)<32 or ord(c)==127 for c in source):
        raise ValueError('Invalid NFS mount source')
    meta=value['metadata']
    required={'format','owner','id','created','source_id','target_id','slot','direction','private',
              'state','archive_required','ended_reason','audio_seconds','wav_bytes','wav_sha256'}
    if not isinstance(meta,dict) or not required<=set(meta) or set(meta)-required-{'packets','missing_packets','corrected_bits','erased_frames','archive_target'}:
        raise ValueError('Invalid completed metadata')
    if (type(meta['format']) is not int or meta['format']!=1 or meta['owner']!=value['owner'] or meta['id']!=value['id']
        or meta['state']!='complete' or meta['archive_required'] is not True
        or type(meta['slot']) is not int or meta['slot'] not in (1,2) or meta['direction'] not in ('RF','NET')
        or type(meta['private']) is not bool or any(type(meta[k]) is not int or not 0<meta[k]<2**24 for k in ('source_id','target_id'))
        or type(meta['created']) not in (int,float) or not 0<=meta['created']<253402300800
        or type(meta['wav_bytes']) is not int or not 44<meta['wav_bytes']<=_MAX_WAV
        or not isinstance(meta['wav_sha256'],str) or not _SHA.fullmatch(meta['wav_sha256'])
        or type(meta['audio_seconds']) not in (int,float) or not 0<meta['audio_seconds']<=300
        or meta['ended_reason'] not in ('ptt_release','timeout','maximum_duration','packet_gap','superseded','recorder_stopped','interrupted')):
        raise ValueError('Unproven completed recording')
    if 'archive_target' in meta:
        target=archive_target(meta['archive_target'])
        if target!={'directory':value['destination'],'source':value['mount_source']}:
            raise ValueError('Archive destination differs from the immutable recording target')
    data=_json(meta)
    if len(data)>16384 or not isinstance(value['metadata_sha256'],str) or hashlib.sha256(data).hexdigest()!=value['metadata_sha256']:
        raise ValueError('Archive metadata hash mismatch')
    for key in ('packets','missing_packets','corrected_bits','erased_frames'):
        if meta.get(key) is not None and (type(meta[key]) is not int or not 0<=meta[key]<=1000000):
            raise ValueError('Invalid archive counters')
    info=os.fstat(audio_fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o077
        or info.st_size!=meta['wav_bytes'] or fcntl.fcntl(audio_fd,fcntl.F_GETFL)&os.O_ACCMODE!=os.O_RDONLY):
        raise ValueError('Archive requires a private read-only local WAV descriptor')
    header=os.pread(audio_fd,44,0)
    if len(header)!=44:raise ValueError('Missing WAV header')
    riff,size,wave,fmt,fmt_size,encoding,channels,rate,byte_rate,align,bits,data_tag,data_size=struct.unpack('<4sI4s4sIHHIIHH4sI',header)
    if ((riff,wave,fmt,fmt_size,encoding,channels,rate,byte_rate,align,bits,data_tag)!=
        (b'RIFF',b'WAVE',b'fmt ',16,1,1,8000,16000,2,16,b'data')
        or size!=info.st_size-8 or data_size!=info.st_size-44 or data_size%2 or meta['audio_seconds']!=data_size/16000):
        raise ValueError('Archive input is not the completed PCM WAV')
    if _digest(audio_fd,info.st_size)!=meta['wav_sha256']:raise ValueError('Archive WAV hash mismatch')
    return data

def _existing(parent,name,size,digest):
    try:descriptor=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,dir_fd=parent)
    except FileNotFoundError:return False
    try:
        info=os.fstat(descriptor)
        # NFS root/all-squash mappings may legitimately change the owner UID.
        if not stat.S_ISREG(info.st_mode) or info.st_size!=size or _digest(descriptor,size)!=digest:
            raise ValueError('Conflicting or incomplete archive target')
        return True
    finally:os.close(descriptor)

def _remove_own_part(parent,name,identity):
    try:
        info=os.stat(name,dir_fd=parent,follow_symlinks=False)
        if stat.S_ISREG(info.st_mode) and (info.st_dev,info.st_ino)==identity:
            os.unlink(name,dir_fd=parent);os.fsync(parent)
    except OSError:pass # Never scan/delete unrelated or old NAS contents.

def _publish(parent,name,size,digest,attempt,reader):
    if _existing(parent,name,size,digest):return
    temporary='.'+name+'.'+attempt+'.part'
    descriptor=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=parent)
    info=os.fstat(descriptor);identity=(info.st_dev,info.st_ino)
    try:
        try:
            offset=0
            while offset<size:
                data=reader(offset,min(65536,size-offset))
                if not isinstance(data,bytes) or not data or len(data)>size-offset:raise ValueError('Incomplete source copy')
                view=memoryview(data)
                while view:
                    count=os.write(descriptor,view)
                    if count<=0:raise OSError('Incomplete NAS write')
                    view=view[count:]
                offset+=len(data)
            os.fsync(descriptor)
        finally:os.close(descriptor)
        if not _existing(parent,temporary,size,digest):raise ValueError('Incomplete temporary archive')
        # NFS rejects renameat2(RENAME_NOREPLACE). Link completed temporary
        # data to its final name, then unlink the temporary name: no-clobber
        # publication without ever replacing an unknown target.
        try:os.link(temporary,name,src_dir_fd=parent,dst_dir_fd=parent,follow_symlinks=False)
        except FileExistsError:
            if not _existing(parent,name,size,digest):raise
        os.fsync(parent)
        if not _existing(parent,name,size,digest):raise ValueError('Published archive missing')
    finally:_remove_own_part(parent,temporary,identity)

def archive(value,audio_fd):
    """Blocking NAS I/O: call only in a fresh child, never the local writer."""
    metadata=_request(value,audio_fd)
    mount=mounted_nfs(value['destination'],value['mount_source'])
    root=_open_directory(value['destination']);date_fd=None
    try:
        _nfs_fd(root,mount['id'])
        date=datetime.fromtimestamp(value['metadata']['created'],timezone.utc).strftime('%Y-%m-%d')
        try:os.mkdir(date,mode=0o700,dir_fd=root);os.fsync(root)
        except FileExistsError:pass
        date_fd=os.open(date,_FLAGS,dir_fd=root);_nfs_fd(date_fd,mount['id'])
        base=value['owner']+'-'+value['id'];meta=value['metadata']
        # Validate BOTH existing final files before publishing either.
        _existing(date_fd,base+'.wav',meta['wav_bytes'],meta['wav_sha256'])
        _existing(date_fd,base+'.json',len(metadata),value['metadata_sha256'])
        _publish(date_fd,base+'.wav',meta['wav_bytes'],meta['wav_sha256'],value['attempt'],
                 lambda offset,count:os.pread(audio_fd,count,offset))
        # A completed JSON file is the pair's commit marker, after WAV fsync.
        _publish(date_fd,base+'.json',len(metadata),value['metadata_sha256'],value['attempt'],
                 lambda offset,count:metadata[offset:offset+count])
        current=mounted_nfs(value['destination'],value['mount_source'])
        if current['id']!=mount['id']:raise ValueError('NFS mount changed before acknowledgement')
        _nfs_fd(root,mount['id'])
        return {'ok':True,'format':1,'owner':value['owner'],'id':value['id'],'attempt':value['attempt'],
                'wav_sha256':meta['wav_sha256'],'metadata_sha256':value['metadata_sha256'],
                'mount_source':value['mount_source'],'relative':date+'/'+base}
    finally:
        if date_fd is not None:os.close(date_fd)
        os.close(root)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('request','audio','guard','lease'):parser.add_argument('--'+name+'-fd',type=int,required=True)
    args=parser.parse_args();descriptors=[args.request_fd,args.audio_fd,args.guard_fd,args.lease_fd]
    if len(set(descriptors))!=4 or any(fd<3 for fd in descriptors):raise SystemExit('Distinct inherited descriptors required')
    import pwd
    isolated=os.environ.get('DMR_RECORDING_NFS_TEST')=='isolated'
    if not isolated and (os.geteuid()==0 or os.geteuid()!=pwd.getpwnam('dmr-recorder').pw_uid):
        raise SystemExit('Run as the dedicated recorder account')
    try:
        for descriptor in descriptors:os.set_inheritable(descriptor,False)
        seals=fcntl.fcntl(args.request_fd,fcntl.F_GET_SEALS)
        required=fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK
        info=os.fstat(args.request_fd)
        if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=32768 or seals&required!=required:
            raise ValueError('Sealed archive request required')
        for descriptor in (args.guard_fd,args.lease_fd):
            info=os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid not in (0,os.geteuid()) or info.st_mode&0o022:
                raise ValueError('Invalid archive lifecycle descriptor')
        value=decode_json(os.pread(args.request_fd,32769,0))
        result=archive(value,args.audio_fd)
    except (OSError,ValueError,KeyError,TypeError,struct.error) as error:
        result={'ok':False,'error':type(error).__name__,'errno':getattr(error,'errno',None)}
    print(json.dumps(result,allow_nan=False),flush=True)

if __name__=='__main__':main()
