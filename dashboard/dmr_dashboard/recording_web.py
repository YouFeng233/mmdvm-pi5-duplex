# SPDX-License-Identifier: GPL-2.0-or-later
"""Authenticated bounded recording listings and byte-range WAV streaming."""
import json
import math
import os
import re
import threading
from urllib.parse import parse_qs,urlsplit

_STREAMS=threading.BoundedSemaphore(2)
_AUDIO=re.compile(r'/api/recordings/([0-9a-f]{32})/audio\.wav')

def handles(path):return path=='/api/recordings' or path.startswith('/api/recordings/')

def _filters(query):
    if len(query)>8192:raise ValueError('Recording filter too large')
    values=parse_qs(query,keep_blank_values=True,strict_parsing=True)
    if set(values)-{'from','to','slot','tg','limit','cursor'} or any(len(v)!=1 for v in values.values()):
        raise ValueError('Invalid recording filters')
    result={}
    for name,target in [('from','start'),('to','end')]:
        if name in values:
            value=float(values[name][0])
            if not math.isfinite(value) or not 0<=value<2**40:raise ValueError('Invalid recording time')
            result[target]=value
    for name,target in [('slot','slot'),('tg','target'),('limit','limit')]:
        if name in values:
            raw=values[name][0]
            if not re.fullmatch(r'[0-9]{1,10}',raw):raise ValueError('Invalid recording filter')
            value=int(raw)
            if not 0<value<2**24 or (name=='slot' and value not in (1,2)) or (name=='limit' and value>100):
                raise ValueError('Invalid recording filter')
            result[target]=value
    if 'cursor' in values:
        from .update_bundle import _json
        result['before']=_json(values['cursor'][0].encode())
    return result

def _range(value,size):
    if value is None:return 0,size-1,False
    match=re.fullmatch(r'bytes=([0-9]*)-([0-9]*)',value)
    if not match or not any(match.groups()):raise ValueError('Invalid byte range')
    first,last=match.groups()
    if not first:
        suffix=int(last)
        if suffix<=0:raise ValueError('Invalid byte suffix')
        return max(0,size-suffix),size-1,True
    start=int(first);end=min(int(last),size-1) if last else size-1
    if start>=size or end<start:raise ValueError('Invalid byte range')
    return start,end,True

def with_contacts(result, identities):
    """Decorate only authenticated lists; never mutate stored WAV/metadata."""
    items=result.get('items',[])
    ids={item['source_id'] for item in items}
    contacts={}
    if identities is not None:
        try:
            if hasattr(identities,'get_many'):
                contacts=identities.get_many(ids)
            else:
                contacts={value:identities.get(str(value),{}) for value in ids}
        except (OSError,ValueError,TypeError):
            contacts={}
    if not isinstance(contacts,dict):contacts={}
    def text(value):return value.strip()[:100] if isinstance(value,str) else ''
    enriched=[]
    for item in items:
        identity=contacts.get(item['source_id']) or {}
        if not isinstance(identity,dict):identity={}
        name=text(identity.get('name'))
        enriched.append({**item,'source_callsign':text(identity.get('callsign')),
                         'source_name':name,'source_alias':text(identity.get('alias')) or name})
    return {**result,'items':enriched}

def serve(handler,auth,reader=None,head=False,*,identities=None):
    if auth is None or not auth.session(handler.cookie_token()):
        return handler.json_response({'error':'请先登录'},401)
    if reader is None:
        try:
            from .recording_rpc import request
            reader=request
        except ImportError:
            return handler.json_response({'error':'录音组件尚未安装'},503)
    parsed=urlsplit(handler.path);path=parsed.path
    started=False
    try:
        if path=='/api/recordings/status' and not parsed.query:
            return handler.json_response(reader('status'))
        if path=='/api/recordings':
            return handler.json_response(with_contacts(reader('list',_filters(parsed.query)),identities))
        match=_AUDIO.fullmatch(path)
        if match is None or parsed.query:return handler.json_response({'error':'录音不存在'},404)
        if not _STREAMS.acquire(blocking=False):
            return handler.json_response({'error':'回放正在使用，请稍后重试'},429)
        try:
            fd,size=reader('audio',{'id':match[1]})
            try:
                try:start,end,partial=_range(handler.headers.get('Range'),size)
                except ValueError:
                    handler.send_response(416)
                    handler.send_header('Content-Range','bytes */'+str(size))
                    handler.send_header('Content-Length','0')
                    handler.send_header('Cache-Control','no-store')
                    handler.end_headers();return
                handler.send_response(206 if partial else 200)
                handler.send_header('Content-Type','audio/wav')
                handler.send_header('Content-Length',str(end-start+1))
                handler.send_header('Accept-Ranges','bytes')
                if partial:handler.send_header('Content-Range',f'bytes {start}-{end}/{size}')
                handler.send_header('Cache-Control','no-store')
                handler.send_header('X-Content-Type-Options','nosniff')
                handler.send_header('Content-Security-Policy',"default-src 'none'; frame-ancestors 'none'")
                handler.end_headers();started=True
                if head:return
                offset=start
                while offset<=end:
                    data=os.pread(fd,min(65536,end-offset+1),offset)
                    if not data:break
                    handler.wfile.write(data);offset+=len(data)
            finally:os.close(fd)
        finally:_STREAMS.release()
    except FileNotFoundError:return handler.json_response({'error':'录音不存在或已清理'},404)
    except ValueError:return handler.json_response({'error':'录音查询参数无效'},400)
    except (OSError,KeyError):
        if started:
            handler.close_connection=True
            return
        return handler.json_response({'error':'录音服务暂不可用；电台转发不受影响'},503)
