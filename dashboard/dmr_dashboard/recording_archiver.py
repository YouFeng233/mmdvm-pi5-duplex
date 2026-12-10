# SPDX-License-Identifier: GPL-2.0-or-later
"""Nonblocking supervisor: NAS I/O belongs exclusively to a fresh child."""
import fcntl
import logging
import os
from pathlib import Path
import stat
import subprocess
import sys
import threading
from .recording_archive import ArchiveQueue
from .recording_store import _json
from .update_bundle import _json as decode_json

_MAX_REPLY=16384

def _checked(fd):
    info=os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0,os.geteuid()) or info.st_nlink!=1 or info.st_mode&0o022:
        raise ValueError('Unsafe archive lifecycle lock')
    return fd

class Archiver:
    """Call tick only on one background thread; status never waits on NAS.

    Parent and child share the same flock open-file descriptions. Release only
    by closing descriptors: LOCK_UN would also unlock a still-running child.
    No database or recording instance descriptor is inherited by the child.
    """
    def __init__(self,stores,lease,*,enabled=False,maintenance_pause=None):
        self.queues=tuple(ArchiveQueue(store,wall=store.wall) for store in stores)
        self.lease=Path(lease);self.enabled=enabled;self.cursor=0
        self.maintenance_pause=Path(maintenance_pause) if maintenance_pause is not None else None
        self.job=None;self.closed=False;self.lock=threading.Lock()
        self.state={'busy':False,'foreign_worker':False,'paused':False,'warning':'','completed':0,'failed':0}

    def _state(self,**changes):
        with self.lock:self.state.update(changes)

    def status(self):
        with self.lock:return dict(self.state)

    def _paused(self):
        path=self.maintenance_pause
        if path is None:return False
        try:info=path.lstat()
        except FileNotFoundError:return False
        # Only root creates/removes this marker under /run/lock. No JSON read or
        # NAS access is needed by the unprivileged recorder to honor the pause.
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022:
            raise ValueError('Unsafe recording maintenance pause')
        return True
    def _lease(self):
        parent=os.open(self.lease.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        try:
            info=os.fstat(parent)
            if info.st_uid not in (0,os.geteuid()) or info.st_mode&0o022:
                raise ValueError('Unsafe archive runtime directory')
            fd=os.open(self.lease.name,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0o600,dir_fd=parent)
        finally:os.close(parent)
        try:
            _checked(fd)
            if os.fstat(fd).st_mode&0o077:raise ValueError('Archive lease must be private')
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return fd
        except BaseException:os.close(fd);raise

    def _guard(self,store):
        fd=os.open(store.write_lock,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
        try:_checked(fd);fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB);return fd
        except BaseException:os.close(fd);raise

    def _command(self,request,audio,guard,lease):
        return [sys.executable,'-B','-m','dmr_dashboard.recording_nfs',
                '--request-fd',str(request),'--audio-fd',str(audio),
                '--guard-fd',str(guard),'--lease-fd',str(lease)]

    def _spawn(self,queue,ticket,guard,lease):
        audio=None;body=None
        try:
            audio,_=queue.store.open_audio(ticket['id']) # Local, outside SQL transaction.
            body=os.memfd_create('dmr-nfs-request',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
            os.fchmod(body,0o600)
            data=_json(ticket)
            if len(data)>32768:raise ValueError('Archive request exceeds protocol')
            offset=0
            while offset<len(data):offset+=os.write(body,data[offset:])
            fcntl.fcntl(body,fcntl.F_ADD_SEALS,fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL)
            process=subprocess.Popen(self._command(body,audio,guard,lease),
                pass_fds=(body,audio,guard,lease),close_fds=True,start_new_session=True,
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            os.set_blocking(process.stdout.fileno(),False)
            return {'queue':queue,'ticket':ticket,'process':process,'guard':guard,'lease':lease,
                    'output':bytearray(),'overflow':False}
        finally:
            if body is not None:os.close(body)
            if audio is not None:os.close(audio)

    def _drain(self,job):
        for _ in range(4): # Bounded work, including a noisy child.
            try:data=os.read(job['process'].stdout.fileno(),8192)
            except BlockingIOError:break
            if not data:break
            if len(job['output'])+len(data)>_MAX_REPLY:
                job['overflow']=True
                if job['process'].poll() is None:job['process'].kill()
                break
            job['output'].extend(data)

    def _finish(self,job):
        self._drain(job)
        if job['process'].poll() is None:return False
        reason='child_failed';success=False
        if job['process'].returncode==0 and not job['overflow']:
            try:receipt=decode_json(bytes(job['output']))
            except (ValueError,TypeError):receipt=None
            if isinstance(receipt,dict) and receipt.get('ok') is True:
                success=job['queue'].acknowledge(job['ticket'],receipt);reason='invalid_receipt'
            else:reason='copy_failed'
        if not success:job['queue'].failed(job['ticket'],reason)
        # If the local commit raised, retain both locks and the completed job.
        # Next tick retries only this local transaction, never another NAS copy.
        key='completed' if success else 'failed'
        with self.lock:
            self.state[key]+=1
            self.state.update(busy=False,foreign_worker=False,warning='' if success else '归档未完成，保留本地录音并稍后重试')
        self._release(job);self.job=None
        return True

    @staticmethod
    def _release(job):
        job['process'].stdout.close()
        os.close(job['guard']);os.close(job['lease'])

    def tick(self):
        if self.closed:return
        if self.job is not None:
            try:self._finish(self.job)
            except Exception:
                self._state(busy=True,warning='归档本地确认未完成，保留待传队列')
                logging.exception('Archive acknowledgement unavailable')
            return
        lease=None;guard=None;ticket=None;queue=None
        try:
            try:lease=self._lease()
            except BlockingIOError:
                self._state(busy=True,foreign_worker=True,paused=False,warning='前一归档进程仍在处理，等待完成');return
            paused=self._paused()
            self._state(busy=False,foreign_worker=False,paused=paused)
            if paused:
                self._state(warning='归档已暂停，待传录音保留');return
            if self.status()['warning']=='归档已暂停，待传录音保留':self._state(warning='')
            if not self.enabled or not self.queues:return
            for offset in range(len(self.queues)):
                index=(self.cursor+offset)%len(self.queues);queue=self.queues[index]
                try:
                    try:guard=self._guard(queue.store)
                    except BlockingIOError:
                        # A power/configuration check owns the exclusive guard.
                        # This is normal contention, not a damaged local queue.
                        return
                    queue.discover()
                    if queue.status()['invalid']:
                        self._state(warning='有归档元数据异常的录音，保留本地文件，请检查队列')
                    ticket=queue.claim()
                    if ticket is not None:
                        self.cursor=(index+1)%len(self.queues)
                        try:self.job=self._spawn(queue,ticket,guard,lease)
                        except (OSError,ValueError):
                            queue.failed(ticket,'source_unavailable')
                            self._state(warning='归档来源暂不可用，保留本地录音并稍后重试')
                            logging.exception('Archive child could not start')
                            return
                        self._state(busy=True,foreign_worker=False)
                        guard=None;lease=None # Ownership transferred to self.job.
                        return
                except Exception:
                    self._state(warning='归档队列暂不可用，本地录音继续')
                    logging.exception('Archive local queue unavailable')
                finally:
                    if guard is not None:os.close(guard);guard=None
        except Exception:
            # Never advertise an unknown lifecycle guard as idle.
            self._state(busy=True,warning='无法确认归档进程状态，请检查本地运行目录')
            logging.exception('Archive lifecycle unavailable')
        finally:
            if guard is not None:os.close(guard)
            if lease is not None:os.close(lease)

    def close(self):
        """Bounded shutdown; a surviving child retains both locks on its own."""
        if self.closed:return
        self.closed=True
        job=self.job
        if job is not None:
            try:
                if job['process'].poll() is not None:self._finish(job)
                else:
                    job['process'].terminate()
                    try:job['process'].wait(timeout=.2)
                    except subprocess.TimeoutExpired:pass
            except Exception:logging.exception('Archive shutdown left a protected pending ticket')
            finally:
                if self.job is not None:
                    self._release(self.job);self.job=None
