# SPDX-License-Identifier: GPL-2.0-or-later
"""Project-owned local WAV/JSON persistence. No capture, NAS or radio operations."""
from contextlib import contextmanager
from datetime import datetime,timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading
import time
import uuid
import wave
from .recording_config import archive_target as validate_archive_target

_ID=re.compile(r'[0-9a-f]{32}')
_REL=re.compile(r'\d{4}-\d{2}-\d{2}/([0-9a-f]{32})')
_MAX_PCM=8000*2*300
_FILES={'audio.wav','metadata.json'}

def _json(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True).encode()

def _sync(directory):
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def _regular(path,maximum):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid()
            or info.st_nlink!=1 or info.st_mode&0o077 or not 0<=info.st_size<=maximum):
            raise ValueError('Invalid project recording file')
        return fd
    except BaseException:os.close(fd);raise

def _read_json(path):
    fd=_regular(path,16384)
    with os.fdopen(fd,'rb') as f:return json.loads(f.read())

def _atomic(path,data):
    temporary=path.with_name('.'+path.name+'-'+uuid.uuid4().hex)
    fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(temporary,path);_sync(path.parent)
    finally:
        if temporary.exists():temporary.unlink()

def _secure_directory(path):
    if not path.is_absolute() or len(path.parts)<3:
        raise ValueError('Recording directory must be a dedicated absolute path')
    # Parent directories must not be controlled by a different account.
    # A sticky system temporary directory is allowed for offline fixtures.
    for directory in [*reversed(path.parents),path]:
        if not directory.exists():directory.mkdir(mode=0o700)
        info=directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0,os.geteuid()):
            raise ValueError('Recording directory has an unsafe parent')
        if info.st_mode&0o022 and not (info.st_uid==0 and info.st_mode&stat.S_ISVTX):
            raise ValueError('Recording directory is writable by another account')
    if path.stat().st_uid!=os.geteuid() or path.stat().st_mode&0o077:
        raise ValueError('Recording directory must be private and owned by recorder')

@contextmanager
def shared_write_lock(path,*,timeout=0):
    path=Path(path);path.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
    if os.geteuid()==0:
        fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK,0o640)
    else:
        fd=os.open(path,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0,os.geteuid())
            or info.st_nlink!=1 or info.st_mode&0o022):
            raise ValueError('Invalid recording write lock')
        deadline=time.monotonic()+timeout
        while True:
            try:fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise
                time.sleep(.02)
        yield
    finally:os.close(fd)

class RecordingStore:
    def __init__(self,directory,write_lock='/run/lock/dmr-recording-writes.lock',wall=time.time,*,expected_owner=None,archive_required=False,archive_target=None):
        self.directory=Path(directory)
        if expected_owner is not None and not (self.directory/'.dmr-recordings.json').is_file():
            raise ValueError('Historical recording root is unavailable')
        if type(archive_required) is not bool:raise ValueError('Invalid archive requirement')
        self.archive_required=archive_required
        if archive_target is not None and not archive_required:raise ValueError('Archive destination requires explicit archiving')
        self.archive_target=None if archive_target is None else validate_archive_target(archive_target)
        _secure_directory(self.directory)
        self.identity=(self.directory.stat().st_dev,self.directory.stat().st_ino)
        self.write_lock=Path(write_lock);self.wall=wall
        self.mutex=threading.RLock();self.active={};self.closed=False;self.incomplete=0;self.corrupt=0
        marker=self.directory/'.dmr-recordings.json'
        if not marker.exists():
            if any(self.directory.iterdir()):
                raise ValueError('Refusing to adopt a nonempty recording directory')
            _atomic(marker,_json({'format':1,'owner':uuid.uuid4().hex}))
        owned=_read_json(marker)
        if set(owned)!={'format','owner'} or owned['format']!=1 or not _ID.fullmatch(owned['owner']):
            raise ValueError('Invalid recording ownership marker')
        self.owner=owned['owner']
        if expected_owner is not None and self.owner!=expected_owner:raise ValueError('Recording ownership changed')
        lock=self.directory/'.instance.lock'
        self.instance=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
        try:
            info=os.fstat(self.instance)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.geteuid() or info.st_mode&0o022:
                raise ValueError('Invalid recorder instance lock')
            fcntl.flock(self.instance,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.staging=self.directory/'.staging'
            self.staging.mkdir(mode=0o700,exist_ok=True)
            if self.staging.is_symlink():raise ValueError('Invalid staging directory')
            self.trash=self.directory/'.trash';self.trash.mkdir(mode=0o700,exist_ok=True)
            if self.trash.is_symlink():raise ValueError('Invalid recording cleanup directory')
            database=self.directory/'index.sqlite3'
            if os.path.lexists(database):
                fd=_regular(database,1024**3);os.close(fd)
            for name in ('index.sqlite3-wal','index.sqlite3-shm'):
                sidecar=self.directory/name
                if os.path.lexists(sidecar):
                    fd=_regular(sidecar,1024**3);os.close(fd)
            self.db=sqlite3.connect(database,timeout=.2,check_same_thread=False)
            os.chmod(database,0o600)
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA synchronous=FULL')
            self.db.execute("""CREATE TABLE IF NOT EXISTS recordings(
                id TEXT PRIMARY KEY,created REAL NOT NULL,slot INTEGER NOT NULL,
                target INTEGER NOT NULL,source INTEGER NOT NULL,direction TEXT NOT NULL,
                private INTEGER NOT NULL,duration REAL NOT NULL,bytes INTEGER NOT NULL,
                relative TEXT NOT NULL UNIQUE,wav_sha256 TEXT NOT NULL,
                archive TEXT NOT NULL,metadata TEXT NOT NULL)""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS recording_archives(
                id TEXT PRIMARY KEY,payload TEXT NOT NULL,attempt TEXT,
                failures INTEGER NOT NULL,retry_at REAL NOT NULL,updated REAL NOT NULL,
                state TEXT NOT NULL,error TEXT NOT NULL,receipt TEXT)""")
            self.db.commit()
        except BaseException:
            os.close(self.instance)
            raise

    def _alive(self):
        if self.closed:raise ValueError('Recording store is closed')
        info=self.directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077
            or (info.st_dev,info.st_ino)!=self.identity):
            raise ValueError('Recording directory changed')

    def _metadata(self,meta,identifier):
        if (not isinstance(meta,dict) or meta.get('owner')!=self.owner
            or meta.get('id')!=identifier or not _ID.fullmatch(identifier)
            or type(meta.get('format')) is not int or meta['format']!=1
            or type(meta.get('created')) not in (int,float) or not 0<=meta['created']<253402300800
            or type(meta.get('slot')) is not int or meta.get('slot') not in (1,2) or meta.get('direction') not in ('RF','NET')
            or type(meta.get('private')) is not bool or type(meta.get('archive_required')) is not bool
            or type(meta.get('source_id')) is not int or not 0<meta['source_id']<2**24
            or type(meta.get('target_id')) is not int or not 0<meta['target_id']<2**24):
            raise ValueError('Invalid project recording metadata')
        if 'archive_target' in meta:
            validate_archive_target(meta['archive_target'])
            if meta['archive_required'] is not True:raise ValueError('Archive target without authorization')
        _json(meta) # Reject non-finite values.
        return meta

    def start(self,p,direction,now):
        self._alive()
        if direction not in ('RF','NET'):raise ValueError('Invalid recording direction')
        guard=shared_write_lock(self.write_lock);guard.__enter__()
        identifier=uuid.uuid4().hex
        folder=self.staging/identifier
        try:
            folder.mkdir(mode=0o700)
            meta=self._metadata({'format':1,'owner':self.owner,'id':identifier,
                'created':self.wall(),'source_id':p.source,'target_id':p.target,
                'slot':p.slot,'direction':direction,'private':p.private,
                'state':'writing','archive_required':self.archive_required},identifier)
            if self.archive_target is not None:meta['archive_target']=dict(self.archive_target)
            _atomic(folder/'metadata.json',_json(meta))
            file=(folder/'audio.wav').open('xb',buffering=16384)
            os.chmod(folder/'audio.wav',0o600)
            audio=wave.open(file,'wb')
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000)
            handle={'id':identifier,'folder':folder,'meta':meta,'file':file,
                    'audio':audio,'bytes':0,'guard':guard}
            with self.mutex:self.active[identifier]=handle
            return handle
        except BaseException:
            if 'audio' in locals():audio.close()
            if 'file' in locals() and not file.closed:file.close()
            guard.__exit__(None,None,None)
            raise

    def write(self,handle,pcm):
        self._alive()
        if (handle is not self.active.get(handle['id']) or
            not isinstance(pcm,bytes) or len(pcm)%2 or handle['bytes']+len(pcm)>_MAX_PCM):
            raise ValueError('Invalid or oversized recording write')
        handle['audio'].writeframesraw(pcm);handle['bytes']+=len(pcm)

    def _index(self,folder,meta):
        identifier=meta['id'];self._metadata(meta,identifier)
        relative=str(folder.relative_to(self.directory))
        if not _REL.fullmatch(relative) or relative.split('/')[1]!=identifier:
            raise ValueError('Invalid completed recording location')
        values=(identifier,meta['created'],meta['slot'],meta['target_id'],meta['source_id'],
                meta['direction'],int(meta['private']),meta['audio_seconds'],
                meta['wav_bytes']+len(_json(meta)),relative,meta['wav_sha256'],
                'pending' if meta['archive_required'] else 'disabled',_json(meta).decode())
        with self.mutex:
            existing=self.db.execute('SELECT relative,metadata FROM recordings WHERE id=?',(identifier,)).fetchone()
            if existing is not None and existing!=(relative,_json(meta).decode()):
                raise ValueError('Conflicting completed recording identity')
            self.db.execute('INSERT OR IGNORE INTO recordings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',values)
            self.db.commit()

    def _commit(self,folder,meta,stats):
        meta=self._metadata(meta,folder.name)
        if (not isinstance(stats,dict) or set(stats)-{'ended_reason','audio_seconds','packets',
            'missing_packets','corrected_bits','erased_frames'}):
            raise ValueError('Invalid recording completion fields')
        for name in ('packets','missing_packets','corrected_bits','erased_frames'):
            value=stats.get(name)
            if value is not None and (type(value) is not int or not 0<=value<=1000000):
                raise ValueError('Invalid recording counters')
        if stats.get('ended_reason') not in ('ptt_release','timeout','maximum_duration','packet_gap',
                                             'superseded','recorder_stopped','interrupted'):
            raise ValueError('Unknown recording end reason')
        with wave.open(str(folder/'audio.wav'),'rb') as audio:
            if (audio.getnchannels(),audio.getsampwidth(),audio.getframerate())!=(1,2,8000):
                raise ValueError('Invalid recording WAV format')
            samples=audio.getnframes()
        fd=_regular(folder/'audio.wav',_MAX_PCM+44)
        with os.fdopen(fd,'rb') as f:
            data=f.read();digest=hashlib.sha256(data).hexdigest()
        if not 0<samples<=8000*300 or len(data)!=44+samples*2:
            raise ValueError('Incomplete or empty recording WAV')
        meta.update(stats);meta.update(state='complete',audio_seconds=samples/8000,
                                     wav_bytes=len(data),wav_sha256=digest)
        _atomic(folder/'metadata.json',_json(meta))
        date=datetime.fromtimestamp(meta['created'],timezone.utc).strftime('%Y-%m-%d')
        parent=self.directory/date;parent.mkdir(mode=0o700,exist_ok=True)
        if parent.is_symlink():raise ValueError('Invalid recording date directory')
        target=parent/meta['id']
        if os.path.lexists(target):raise ValueError('Recording identity already exists')
        os.rename(folder,target);_sync(parent);_sync(self.staging)
        self._index(target,meta)

    def finish(self,handle,stats):
        if handle is not self.active.get(handle['id']):raise ValueError('Unknown recording writer')
        try:
            handle['audio'].close();handle['file'].flush();os.fsync(handle['file'].fileno())
            handle['file'].close()
            self._commit(handle['folder'],handle['meta'],stats)
        finally:self._release(handle)

    def _release(self,handle):
        with self.mutex:self.active.pop(handle['id'],None)
        try:
            if not handle['file'].closed:handle['file'].close()
        finally:handle['guard'].__exit__(None,None,None)

    def _remove_stage(self,folder,meta):
        self._metadata(meta,folder.name)
        if set(p.name for p in folder.iterdir())-_FILES:
            raise ValueError('Unknown files in recording stage')
        for name in ('audio.wav','metadata.json'):
            file=folder/name
            if file.exists() or file.is_symlink():
                fd=_regular(file,_MAX_PCM+16384);os.close(fd);file.unlink()
        folder.rmdir();_sync(self.staging)

    def abort(self,handle,reason):
        if handle is not self.active.get(handle['id']):return
        try:
            handle['audio'].close();handle['file'].close()
            # Persist a tombstone before deletion; interrupted abort cannot
            # later resurrect privacy-rejected PCM as a recovered recording.
            handle['meta'].update(state='aborted',ended_reason=reason)
            _atomic(handle['folder']/'metadata.json',_json(handle['meta']))
            self._remove_stage(handle['folder'],handle['meta'])
        finally:self._release(handle)

    def recover(self):
        """Only run before capture starts, while holding the shared power lock."""
        self._alive()
        if self.active:raise ValueError('Cannot recover while recording')
        count=0;self.incomplete=0;self.corrupt=0
        with shared_write_lock(self.write_lock,timeout=30):
            self._recover_trash()
            for folder in self.staging.iterdir():
                if not _ID.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():continue
                meta=self._metadata(_read_json(folder/'metadata.json'),folder.name)
                if meta.get('state')=='aborted':
                    self._remove_stage(folder,meta);continue
                if meta.get('state')=='writing':
                    # An interrupted PTT is not proven complete. In particular
                    # a disk failure could have prevented an abort tombstone.
                    # Preserve it privately, never auto-publish or archive it.
                    self.incomplete+=1
                    continue
                if meta.get('state')!='complete':
                    self.corrupt+=1
                    continue
                fd=self._verified_audio(folder,meta);os.close(fd)
                stats={name:meta.get(name) for name in ('ended_reason','packets','missing_packets','corrected_bits','erased_frames')}
                self._commit(folder,meta,stats);count+=1
            # A crash after directory rename but before SQLite commit is
            # reconciled from our immutable, owned WAV+JSON pair.
            for date in self.directory.iterdir():
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',date.name) or date.is_symlink() or not date.is_dir():continue
                for folder in date.iterdir():
                    if not _ID.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():continue
                    meta=self._metadata(_read_json(folder/'metadata.json'),folder.name)
                    if meta.get('state')!='complete':raise ValueError('Unfinished final recording')
                    fd=self._verified_audio(folder,meta);os.close(fd)
                    self._index(folder,meta)
        return count

    def _completed_folder(self,relative,identifier):
        if not isinstance(relative,str) or not _REL.fullmatch(relative) or relative.split('/')[1]!=identifier:
            raise ValueError('Invalid completed recording location')
        folder=self.directory/relative
        for directory in (folder.parent,folder):
            info=directory.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:
                raise ValueError('Invalid completed recording directory')
        return folder

    def _clean_trash(self,folder,meta):
        self._metadata(meta,folder.name)
        if meta.get('state')!='complete':raise ValueError('Cleanup requires completed recording')
        if set(item.name for item in folder.iterdir())-_FILES:raise ValueError('Foreign file in cleanup directory')
        audio=folder/'audio.wav'
        if os.path.lexists(audio):
            fd=self._verified_audio(folder,meta);os.close(fd);audio.unlink()
        metadata=folder/'metadata.json'
        if os.path.lexists(metadata):
            actual=_read_json(metadata)
            if actual!=meta:raise ValueError('Cleanup metadata changed')
            metadata.unlink()
        folder.rmdir();_sync(self.trash)

    def _recover_trash(self):
        for folder in self.trash.iterdir():
            if not _ID.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():continue
            if not list(folder.iterdir()):
                folder.rmdir();_sync(self.trash);continue
            meta=self._metadata(_read_json(folder/'metadata.json'),folder.name)
            with self.mutex:
                row=self.db.execute('SELECT relative,metadata,archive FROM recordings WHERE id=?',(folder.name,)).fetchone()
                if row is not None:
                    relative,serialized,archive=row
                    if not _REL.fullmatch(relative) or relative.split('/')[1]!=folder.name:raise ValueError('Invalid cleanup journal path')
                    if serialized!=_json(meta).decode():raise ValueError('Cleanup journal differs from index')
                    fd=self._verified_audio(folder,meta);os.close(fd)
                    if archive=='pending' or (meta.get('archive_required') is True and archive!='archived'):
                        # A conflicting pending archive is restored, never
                        # silently deleted by interrupted local maintenance.
                        target=self.directory/relative
                        if os.path.lexists(target):raise ValueError('Conflicting cleanup recovery')
                        target.parent.mkdir(mode=0o700,exist_ok=True)
                        os.rename(folder,target);_sync(target.parent);_sync(self.trash)
                        continue
                    self.db.execute('DELETE FROM recordings WHERE id=?',(folder.name,))
                    self.db.execute('DELETE FROM recording_archives WHERE id=?',(folder.name,));self.db.commit()
            self._clean_trash(folder,meta)

    def candidates(self,*,expired_before=None,limit=32):
        self._alive()
        if type(limit) is not int or not 1<=limit<=128:raise ValueError('Invalid cleanup batch')
        where="(archive='archived' OR (archive='disabled' AND json_extract(metadata,'$.archive_required')=0))"
        params=[]
        if expired_before is not None:where+=' AND created<?';params.append(expired_before)
        with self.mutex:
            rows=self.db.execute('SELECT id,created,bytes FROM recordings WHERE '+where+
                                 ' ORDER BY created,id LIMIT ?',params+[limit]).fetchall()
        return [dict(id=row[0],created=row[1],bytes=row[2]) for row in rows]

    def delete_completed(self,identifier):
        """Delete only an indexed, completed owned pair eligible for cleanup."""
        self._alive()
        if not isinstance(identifier,str) or not _ID.fullmatch(identifier):raise ValueError('Invalid cleanup identity')
        with shared_write_lock(self.write_lock),self.mutex:
            row=self.db.execute('SELECT relative,metadata,archive FROM recordings WHERE id=?',(identifier,)).fetchone()
            if row is None:return False
            relative,serialized,archive=row;meta=self._metadata(json.loads(serialized),identifier)
            if archive not in ('disabled','archived') or (meta.get('archive_required') is True and archive!='archived'):
                return False
            folder=self._completed_folder(relative,identifier)
            if set(item.name for item in folder.iterdir())!=_FILES:raise ValueError('Recording has foreign files')
            if _read_json(folder/'metadata.json')!=meta:raise ValueError('Recording metadata changed')
            fd=self._verified_audio(folder,meta);os.close(fd)
            target=self.trash/identifier
            if os.path.lexists(target):raise ValueError('Existing cleanup journal requires recovery')
            os.rename(folder,target);_sync(folder.parent);_sync(self.trash)
            self.db.execute('DELETE FROM recordings WHERE id=?',(identifier,))
            self.db.execute('DELETE FROM recording_archives WHERE id=?',(identifier,));self.db.commit()
            self._clean_trash(target,meta)
        return True

    def usage(self):
        """Actual completed bytes plus bounded active/incomplete local data."""
        self._alive()
        with self.mutex:
            completed=self.db.execute('SELECT COALESCE(sum(bytes),0) FROM recordings').fetchone()[0]
            active=sum(h['bytes']+44+len(_json(h['meta'])) for h in self.active.values())
            active_count=len(self.active)
        incomplete=0
        # A crash/failure after index deletion can leave a cleanup journal.
        # Keep those bytes charged until recovery actually removes them.
        # Counting a still-indexed journal twice is deliberately conservative.
        for parent in (self.staging,self.trash):
            for folder in parent.iterdir():
                if (parent==self.staging and folder.name in self.active) or not _ID.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():continue
                for name in _FILES:
                    path=folder/name
                    if os.path.lexists(path):
                        fd=_regular(path,_MAX_PCM+16384)
                        try:incomplete+=os.fstat(fd).st_size
                        finally:os.close(fd)
        return dict(completed_bytes=completed,active_bytes=active,incomplete_bytes=incomplete,
                    active_reservations=active_count*(_MAX_PCM+16384))

    def listing(self,*,start=None,end=None,slot=None,target=None,limit=50,before=None):
        self._alive()
        if type(limit) is not int or not 1<=limit<=100:raise ValueError('Invalid recording page size')
        clauses=[];values=[]
        for column,operator,value in [('created','>=',start),('created','<=',end),
                                      ('slot','=',slot),('target','=',target)]:
            if value is not None:
                if column=='created':
                    if type(value) not in (int,float) or not 0<=value<2**40:raise ValueError('Invalid recording time')
                elif type(value) is not int or not 0<value<2**24 or (column=='slot' and value not in (1,2)):
                    raise ValueError('Invalid recording filter')
                clauses.append(column+operator+'?');values.append(value)
        if before is not None:
            if not isinstance(before,dict) or set(before)!={'created','id'} or not _ID.fullmatch(str(before['id'])):
                raise ValueError('Invalid recording cursor')
            if type(before['created']) not in (int,float) or not 0<=before['created']<2**40:raise ValueError('Invalid recording cursor')
            clauses.append('(created < ? OR (created = ? AND id < ?))')
            values += [before['created'],before['created'],before['id']]
        where=' WHERE '+' AND '.join(clauses) if clauses else ''
        with self.mutex:
            rows=self.db.execute('SELECT metadata,archive FROM recordings'+where+
                                 ' ORDER BY created DESC,id DESC LIMIT ?',values+[limit+1]).fetchall()
        items=[]
        for serialized,archive in rows[:limit]:
            meta=json.loads(serialized)
            items.append({name:meta.get(name) for name in ('id','created','slot','source_id','target_id','direction',
                'private','audio_seconds','ended_reason','missing_packets','corrected_bits','erased_frames')})
            items[-1]['archive']=archive
        cursor={'created':items[-1]['created'],'id':items[-1]['id']} if len(rows)>limit else None
        return {'items':items,'next':cursor}

    def _verified_audio(self,folder,meta):
        size=meta.get('wav_bytes');digest=meta.get('wav_sha256')
        if (meta.get('state')!='complete' or type(size) is not int or not 44<size<=_MAX_PCM+44
            or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest)):
            raise ValueError('Invalid completed audio metadata')
        fd=_regular(folder/'audio.wav',_MAX_PCM+44)
        try:
            if os.fstat(fd).st_size!=size:raise ValueError('Recording size changed')
            checksum=hashlib.sha256()
            while True:
                data=os.read(fd,65536)
                if not data:break
                checksum.update(data)
            if checksum.hexdigest()!=digest:raise ValueError('Recording audio changed')
            os.lseek(fd,0,os.SEEK_SET)
            return fd
        except BaseException:os.close(fd);raise

    def open_audio(self,identifier):
        self._alive()
        if not isinstance(identifier,str) or not _ID.fullmatch(identifier):raise ValueError('Invalid recording ID')
        with self.mutex:
            row=self.db.execute('SELECT relative,metadata FROM recordings WHERE id=?',(identifier,)).fetchone()
        if row is None:raise FileNotFoundError('Recording unavailable')
        relative,serialized=row
        if not _REL.fullmatch(relative) or relative.split('/')[1]!=identifier:
            raise ValueError('Invalid recording index')
        folder=self._completed_folder(relative,identifier)
        meta=self._metadata(_read_json(folder/'metadata.json'),identifier)
        if meta!=json.loads(serialized) or meta.get('state')!='complete':raise ValueError('Recording metadata changed')
        return self._verified_audio(folder,meta),meta['wav_bytes']

    def status(self):
        self._alive()
        info=os.statvfs(self.directory)
        with self.mutex:
            count,used=self.db.execute('SELECT count(*),COALESCE(sum(bytes),0) FROM recordings').fetchone()
            pending=self.db.execute("SELECT count(*) FROM recordings WHERE archive='pending'").fetchone()[0]
            writers=len(self.active)
        return dict(recordings=count,completed_bytes=used,free_bytes=info.f_bavail*info.f_frsize,
                    total_bytes=info.f_blocks*info.f_frsize,pending_archive=pending,active_writers=writers,
                    incomplete_segments=self.incomplete,corrupt_segments=self.corrupt)

    def close(self):
        if self.closed:return
        if self.active:raise ValueError('Active recordings must be finalized or aborted first')
        self.db.close();os.close(self.instance);self.closed=True
