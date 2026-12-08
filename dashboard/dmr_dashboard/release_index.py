"""Bounded Ed25519-signed application channel pointers, not install authority."""
import base64
from http.client import HTTPException
import os
from pathlib import Path
import re
import ssl
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request,HTTPSHandler,build_opener
from . import update_bundle as bundles

MAX_INDEX=16384
MAX_VALIDITY=90*24*3600
FIELDS={'schema','product','architecture','kind','channel','key_id','version','sequence','bundle_url','archive_sha256','issued_at','expires_at'}


def _metadata(raw,key_id,channel,now):
    value=bundles._json(raw)
    if not isinstance(value,dict) or set(value)!=FIELDS:raise ValueError('Invalid release index fields')
    if (type(value['schema']) is not int or value['schema']!=1 or value['product']!=bundles.PRODUCT
        or value['architecture']!='arm64' or value['kind']!='application-index'
        or value['channel']!=channel or channel not in ('stable','preview') or value['key_id']!=key_id):
        raise ValueError('Wrong release index identity')
    if not bundles._integer(value['sequence']) or value['sequence']==0:raise ValueError('Invalid release index sequence')
    if not bundles._version(value['version']):raise ValueError('Invalid release index version')
    if not isinstance(value['archive_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',value['archive_sha256']):raise ValueError('Invalid release archive digest')
    bundles._https_url(value['bundle_url'])
    issued=value['issued_at'];expires=value['expires_at']
    if (not bundles._integer(issued) or not bundles._integer(expires) or not 0<expires-issued<=MAX_VALIDITY
        or issued>now+300 or expires<=now):raise ValueError('Release index expired, future-dated or too long-lived')
    return value


def verify_index(raw,public_key,channel,*,now=None):
    if not isinstance(raw,bytes) or len(raw)>MAX_INDEX:raise ValueError('Release index exceeds limit')
    key_id=bundles._public_key(public_key)
    envelope=bundles._json(raw)
    if not isinstance(envelope,dict) or set(envelope)!={'metadata','signature'}:raise ValueError('Invalid release index envelope')
    try:
        metadata=base64.b64decode(envelope['metadata'],validate=True)
        signature=base64.b64decode(envelope['signature'],validate=True)
    except (ValueError,TypeError):raise ValueError('Invalid release index encoding') from None
    if len(metadata)>8192 or len(signature)!=64:raise ValueError('Invalid release index signature length')
    with tempfile.TemporaryDirectory(prefix='dmr-index-verify-') as directory:
        work=Path(directory);(work/'key.der').write_bytes(public_key);(work/'metadata').write_bytes(metadata);(work/'signature').write_bytes(signature)
        bundles._openssl(['pkeyutl','-verify','-rawin','-pubin','-keyform','DER','-inkey',str(work/'key.der'),'-in',str(work/'metadata'),'-sigfile',str(work/'signature')])
    return _metadata(metadata,key_id,channel,int(time.time()) if now is None else now)


def download_index(url):
    bundles._https_url(url)
    opener=build_opener(bundles._HTTPSRedirects(),HTTPSHandler(context=ssl.create_default_context()))
    deadline=time.monotonic()+20
    try:
        with opener.open(Request(url,headers={'User-Agent':'DMR-Desk-Updater/1'}),timeout=10) as response:
            if response.status!=200:raise ValueError('Unexpected release index response')
            declared=response.headers.get('Content-Length')
            if declared is not None and (not declared.isdecimal() or not 0<int(declared)<=MAX_INDEX):raise ValueError('Release index exceeds limit')
            chunks=[];received=0
            while True:
                if time.monotonic()>deadline:raise ValueError('Release index download deadline exceeded')
                data=response.read1(min(4096,MAX_INDEX+1-received))
                if not data:break
                chunks.append(data);received+=len(data)
                if received>MAX_INDEX:raise ValueError('Release index exceeds limit')
            if not received or (declared is not None and received!=int(declared)):raise ValueError('Release index exceeds limit or is truncated')
            return b''.join(chunks)
    except (OSError,URLError,HTTPException,ValueError):raise ValueError('Release index download failed') from None


def build_index(package,signing_key,output,bundle_url,channel,*,validity_days=30,now=None):
    if type(validity_days) is not int or not 1<=validity_days<=90:raise ValueError('Index validity must be 1 to 90 days')
    issued=int(time.time()) if now is None else now
    secret=bundles._read_regular(signing_key,16384,trusted=True,secret=True)
    with tempfile.TemporaryDirectory(prefix='dmr-index-sign-') as directory:
        work=Path(directory);private=work/'key.pem';private.write_bytes(secret);private.chmod(0o600)
        public=work/'public.der';bundles._openssl(['pkey','-in',str(private),'-pubout','-outform','DER','-out',str(public)])
        verified=bundles.verify_bundle(package,public,0)
        value={'schema':1,'product':bundles.PRODUCT,'architecture':'arm64','kind':'application-index','channel':channel,
               'key_id':bundles._public_key(public.read_bytes()),'version':verified.manifest['version'],'sequence':verified.manifest['sequence'],
               'bundle_url':bundle_url,'archive_sha256':verified.archive_sha256,'issued_at':issued,'expires_at':issued+validity_days*24*3600}
        import json
        raw=json.dumps(value,sort_keys=True,separators=(',',':')).encode()+b'\n';_metadata(raw,value['key_id'],channel,issued)
        (work/'metadata').write_bytes(raw)
        bundles._openssl(['pkeyutl','-sign','-rawin','-inkey',str(private),'-in',str(work/'metadata'),'-out',str(work/'signature')])
        envelope=json.dumps({'metadata':base64.b64encode(raw).decode(),'signature':base64.b64encode((work/'signature').read_bytes()).decode()},sort_keys=True).encode()+b'\n'
        verify_index(envelope,public.read_bytes(),channel,now=issued)
        with Path(output).open('xb') as target:target.write(envelope);target.flush();os.fsync(target.fileno())
    return {name:value[name] for name in ('version','sequence','key_id','channel','archive_sha256','issued_at','expires_at')}
