# SPDX-License-Identifier: GPL-2.0-or-later
"""Multiple registered local roots, nonblocking admission and bounded cleanup."""
import os
from pathlib import Path
import threading
import time
from .recording_config import require_local,validate,channel_authorized
from .recording_store import RecordingStore

RESERVATION=8000*2*300+16384

class RecordingPaused(OSError):pass

class Catalog:
    def __init__(self,config,*,root=Path('/'),write_lock=None,wall=time.time,mountinfo=Path('/proc/self/mountinfo')):
        self.config=validate(config);self.root=Path(root);self.wall=wall
        self.lock=Path(write_lock or self.root/'run/lock/dmr-recording-writes.lock')
        self.stores=[];self.missing=[];self.warning='';self.maintenance_needed=threading.Event()
        self.mutex=threading.RLock()
        self.authorized=frozenset(tuple(item[key] for key in ('slot','target','private','direction'))
                                  for item in self.config['channels'])
        current=self.config['directory']
        roots=[{'directory':current,'owner':next((item['owner'] for item in self.config['previous'] if item['directory']==current),None)}]
        roots += [item for item in self.config['previous'] if item['directory']!=current]
        for index,item in enumerate(roots):
            path=self.root/item['directory'].lstrip('/')
            store=None
            try:
                require_local(path,mountinfo)
                store=RecordingStore(path,self.lock,wall,expected_owner=item['owner'],
                                     archive_required=self.config['nfs_enabled'],
                                     archive_target={'directory':self.config['nfs_directory'],'source':self.config['nfs_source']}
                                     if self.config['nfs_enabled'] else None)
                store.recover()
                self.stores.append((item['directory'],store))
            except Exception:
                if store is not None:store.close()
                if index==0:
                    for _,store in self.stores:store.close()
                    raise
                self.missing.append(item['directory'])
        self.current=self.stores[0][1]

    def totals(self):
        result={'completed_bytes':0,'active_bytes':0,'incomplete_bytes':0,'active_reservations':0}
        for _,store in self.stores:
            usage=store.usage()
            for name in result:result[name]+=usage[name]
        return result

    def admission(self):
        if self.missing:raise RecordingPaused('历史录音目录不可用，容量未确认，暂停新录音')
        totals=self.totals();info=os.statvfs(self.current.directory)
        free=info.f_bavail*info.f_frsize
        reserved=totals['active_reservations']
        if free<self.config['min_free_bytes']+reserved+RESERVATION:
            raise RecordingPaused('本地可用空间过低，已暂停新录音；电台继续收发')
        occupied=totals['completed_bytes']+totals['incomplete_bytes']+reserved
        if occupied+RESERVATION>self.config['limit_bytes']:
            self.maintenance_needed.set()
            raise RecordingPaused('录音容量已满或有未归档保护文件，暂停新录音')
        return True

    def start(self,packet,direction,now):
        if not self.config['enabled'] or not channel_authorized(self.authorized,(packet.slot,packet.target,packet.private,direction)):
            raise RecordingPaused('该信道没有启用录音授权')
        with self.mutex:
            try:self.admission()
            except RecordingPaused as error:self.warning=str(error);raise
            handle=self.current.start(packet,direction,now)
            self.warning=''
            return handle

    def write(self,handle,pcm):return self.current.write(handle,pcm)
    def finish(self,handle,stats):
        try:return self.current.finish(handle,stats)
        finally:self.maintenance_needed.set()
    def abort(self,handle,reason):return self.current.abort(handle,reason)

    def cleanup(self,*,maximum=16,budget_seconds=.3):
        """Expiry first; only then oldest quota candidates; bounded per pass."""
        if self.missing:return {'deleted':0,'blocked':True}
        deadline=time.monotonic()+budget_seconds;deleted=0
        days=self.config['retention_days']
        cutoff=self.wall()-days*86400 if days else None
        # Every pass first considers eligible expired entries across all roots.
        candidates=[]
        if cutoff is not None:
            for _,store in self.stores:
                candidates += [(item['created'],item['id'],store) for item in store.candidates(expired_before=cutoff,limit=maximum)]
        candidates.sort(key=lambda item:(item[0],item[1]))
        for _,identifier,store in candidates:
            if deleted>=maximum or time.monotonic()>=deadline:break
            if store.delete_completed(identifier):deleted+=1
        # If the expiry batch was not exhausted, no quota deletion may jump it.
        if len(candidates)>deleted:
            return {'deleted':deleted,'more':True,'blocked':False}
        usage=self.totals()
        occupied=usage['completed_bytes']+usage['incomplete_bytes']+usage['active_reservations']
        target=self.config['limit_bytes']-RESERVATION
        if occupied>target and deleted<maximum and time.monotonic()<deadline:
            candidates=[]
            for _,store in self.stores:
                candidates += [(item['created'],item['id'],item['bytes'],store) for item in store.candidates(limit=maximum)]
            candidates.sort(key=lambda item:(item[0],item[1]))
            for _,identifier,size,store in candidates:
                if occupied<=target or deleted>=maximum or time.monotonic()>=deadline:break
                if store.delete_completed(identifier):deleted+=1;occupied-=size
        more=occupied>target and deleted>0
        blocked=occupied>target and deleted==0
        if blocked:self.warning='录音容量已满或有未归档保护文件，暂停新录音'
        elif not more:
            try:self.admission();self.warning=''
            except RecordingPaused as error:self.warning=str(error)
        return {'deleted':deleted,'more':more,'blocked':blocked}

    def listing(self,**filters):
        # Each store validates parameters and returns at most limit entries.
        limit=filters.get('limit',50);all_items=[];more=False
        for _,store in self.stores:
            page=store.listing(**filters);all_items+=page['items'];more=more or page['next'] is not None
        all_items.sort(key=lambda item:(item['created'],item['id']),reverse=True)
        items=all_items[:limit]
        next_cursor={'created':items[-1]['created'],'id':items[-1]['id']} if items and (more or len(all_items)>limit) else None
        return {'items':items,'next':next_cursor}

    def open_audio(self,identifier):
        for _,store in self.stores:
            try:return store.open_audio(identifier)
            except FileNotFoundError:pass
        raise FileNotFoundError('Recording unavailable')

    def status(self):
        summary=self.current.status()
        for _,store in self.stores[1:]:
            values=store.status()
            for name in ('recordings','completed_bytes','pending_archive','active_writers','incomplete_segments','corrupt_segments'):
                summary[name]+=values[name]
        return {**summary,'enabled':self.config['enabled'],'limit_bytes':self.config['limit_bytes'],
                'nfs_enabled':self.config['nfs_enabled'],'retention_days':self.config['retention_days'],'min_free_bytes':self.config['min_free_bytes'],
                'warning':self.warning,'missing_roots':len(self.missing),'primary_owner':self.current.owner,
                'registered_roots':[{'directory':name,'owner':store.owner} for name,store in self.stores]}

    def close(self):
        for _,store in self.stores:store.close()
