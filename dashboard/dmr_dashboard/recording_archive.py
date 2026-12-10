# SPDX-License-Identifier: GPL-2.0-or-later
"""Local durable archive tickets. No NAS filesystem calls or subprocesses."""
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import json
import math
import re
import time
import uuid
from .recording_config import archive_target
from .recording_store import _json,shared_write_lock

_ID=re.compile(r'[0-9a-f]{32}')

class ArchiveQueue:
    """All transactions are bounded local work under the store's mutex.

    A scheduler must hold the global archive lease and shared power guard from
    claim through child completion and acknowledgement. Tickets persist after
    crashes; a later claim gets a new attempt nonce. No success is inferred from
    process exit status, a NAS filename or a former process's late receipt.
    """
    def __init__(self,store,*,wall=time.time):
        self.store=store;self.wall=wall

    def _now(self):
        value=self.wall()
        if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<253402300800:
            raise ValueError('Invalid archive clock')
        return value

    @contextmanager
    def _transaction(self):
        store=self.store
        with shared_write_lock(store.write_lock),store.mutex:
            # Never accidentally commit or roll back a previous writer's
            # interrupted transaction on this shared local connection.
            if store.db.in_transaction:
                raise OSError('Unfinished local recording transaction')
            with store.db:yield

    def _payload(self,meta):
        store=self.store
        store._metadata(meta,meta['id'])
        if meta.get('state')!='complete' or meta['archive_required'] is not True:
            raise ValueError('Archive requires completed authorized audio')
        target=archive_target(meta.get('archive_target'))
        return {'format':1,'owner':store.owner,'id':meta['id'],
                'destination':target['directory'],'mount_source':target['source'],
                'metadata':meta,'metadata_sha256':hashlib.sha256(_json(meta)).hexdigest()}

    def discover(self,*,limit=16):
        """Recover jobs from completed immutable metadata, including DB rebuilds.

        Older unbound pending recordings remain protected and are reported as
        invalid; never silently adopt the currently configured NAS for them.
        """
        if type(limit) is not int or not 1<=limit<=128:raise ValueError('Invalid archive batch')
        store=self.store;store._alive();now=self._now();count=0
        with self._transaction():
            rows=store.db.execute("""SELECT r.id,r.metadata FROM recordings r
                LEFT JOIN recording_archives a ON a.id=r.id
                WHERE r.archive='pending' AND a.id IS NULL
                ORDER BY r.created,r.id LIMIT ?""",(limit,)).fetchall()
            for identifier,serialized in rows:
                state='pending';error=''
                try:
                    meta=json.loads(serialized);payload=self._payload(meta)
                    if payload['id']!=identifier:raise ValueError('Archive identity mismatch')
                    data=_json(payload).decode()
                except (ValueError,KeyError,TypeError):
                    data='{}';state='invalid';error='invalid_metadata'
                store.db.execute('INSERT INTO recording_archives VALUES(?,?,NULL,0,?,?,?, ?,NULL)',
                                 (identifier,data,now,now,state,error));count+=1
        return count

    def _same(self,ticket,row):
        """Match a claimed ticket against durable payload AND current index."""
        payload,attempt,serialized=row
        value=json.loads(payload)
        return (isinstance(ticket,dict) and set(ticket)==set(value)|{'attempt'}
                and ticket.get('attempt')==attempt and isinstance(attempt,str) and _ID.fullmatch(attempt)
                and _json({k:v for k,v in ticket.items() if k!='attempt'})==_json(value)
                and _json(self._payload(json.loads(serialized)))==_json(value))

    def claim(self):
        store=self.store;store._alive();now=self._now()
        with self._transaction():
            # A clock step backwards must not leave a retry waiting for the old
            # wall clock indefinitely. Normal delays are bounded by 300 seconds.
            row=store.db.execute("""SELECT a.id,a.payload,r.metadata FROM recording_archives a
                JOIN recordings r ON r.id=a.id
                WHERE a.state='pending' AND r.archive='pending'
                AND (a.retry_at<=? OR a.retry_at>?)
                ORDER BY r.created,r.id LIMIT 1""",(now,now+300)).fetchone()
            if row is None:return None
            identifier,payload,serialized=row
            try:
                value=json.loads(payload)
                if _json(self._payload(json.loads(serialized)))!=_json(value) or value['id']!=identifier:
                    raise ValueError('Archive job changed')
            except (ValueError,KeyError,TypeError):
                store.db.execute("UPDATE recording_archives SET state='invalid',error='invalid_metadata' WHERE id=?",(identifier,))
                return None
            attempt=uuid.uuid4().hex
            store.db.execute('UPDATE recording_archives SET attempt=?,updated=? WHERE id=?',(attempt,now,identifier))
            return {**value,'attempt':attempt}

    def failed(self,ticket,reason='copy_failed'):
        if reason not in ('copy_failed','child_failed','invalid_receipt','source_unavailable'):
            raise ValueError('Invalid archive failure category')
        if not isinstance(ticket,dict) or not isinstance(ticket.get('id'),str) or not _ID.fullmatch(ticket['id']):
            return False
        store=self.store;store._alive();now=self._now()
        with self._transaction():
            row=store.db.execute("""SELECT a.payload,a.attempt,r.metadata,a.failures FROM recording_archives a
                JOIN recordings r ON r.id=a.id WHERE a.id=? AND a.state='pending' AND r.archive='pending'""",
                (ticket['id'],)).fetchone()
            if row is None:return False
            try:matches=self._same(ticket,row[:3])
            except (ValueError,KeyError,TypeError):matches=False
            if not matches:return False
            failures=min(row[3]+1,1_000_000);delay=min(300,5*2**min(failures-1,6))
            store.db.execute("""UPDATE recording_archives SET attempt=NULL,failures=?,retry_at=?,updated=?,error=?
                WHERE id=?""",(failures,now+delay,now,reason,ticket['id']))
            return True

    def acknowledge(self,ticket,receipt):
        """Atomically mark queue AND index after an exact successful receipt.

        Caller still owns both lifecycle locks. The remote copy's success does
        not mutate immutable metadata; rebuilding the index re-verifies the
        same remote pair rather than assuming former acknowledgements.
        """
        if not isinstance(ticket,dict) or not isinstance(ticket.get('id'),str) or not _ID.fullmatch(ticket['id']):
            return False
        store=self.store;store._alive();now=self._now()
        with self._transaction():
            row=store.db.execute("""SELECT a.payload,a.attempt,r.metadata,a.state,a.receipt,r.archive
                FROM recording_archives a JOIN recordings r ON r.id=a.id WHERE a.id=?""",
                (ticket['id'],)).fetchone()
            if row is None:return False
            try:
                if not self._same(ticket,row[:3]):return False
                date=datetime.fromtimestamp(ticket['metadata']['created'],timezone.utc).strftime('%Y-%m-%d')
                expected={'ok':True,'format':1,'owner':store.owner,'id':ticket['id'],'attempt':ticket['attempt'],
                          'wav_sha256':ticket['metadata']['wav_sha256'],'metadata_sha256':ticket['metadata_sha256'],
                          'mount_source':ticket['mount_source'],'relative':date+'/'+store.owner+'-'+ticket['id']}
                if not isinstance(receipt,dict) or _json(receipt)!=_json(expected):return False
            except (ValueError,KeyError,TypeError):return False
            serialized=_json(receipt).decode()
            if row[3]=='archived' and row[5]=='archived':return row[4]==serialized
            if row[3]!='pending' or row[5]!='pending':return False
            store.db.execute("UPDATE recordings SET archive='archived' WHERE id=?",(ticket['id'],))
            store.db.execute("""UPDATE recording_archives SET state='archived',receipt=?,updated=?,error=''
                WHERE id=?""",(serialized,now,ticket['id']))
            return True

    def status(self):
        store=self.store;store._alive()
        with store.mutex:
            rows=dict(store.db.execute('SELECT state,count(*) FROM recording_archives GROUP BY state').fetchall())
            failures=store.db.execute("SELECT count(*) FROM recording_archives WHERE state='pending' AND failures>0").fetchone()[0]
        return {'queued':rows.get('pending',0),'invalid':rows.get('invalid',0),'retrying':failures}
