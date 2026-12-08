"""Fetch a signed application bundle from a root-provisioned HTTPS channel."""
import argparse
import json
import os
from pathlib import Path
from . import update_bundle as bundles
from .app_transaction import _atomic_json
from .maintenance import configuration_lock


def load_channel(root):
    root=bundles._device_root(root)
    _,key_id,_=bundles._load_trust(root)
    value=bundles._json(bundles._read_regular(bundles._under(root,'etc/dmr-updates/channel.json'),16384,trusted=True))
    if (not isinstance(value,dict) or set(value)!={'schema','product','name','key_id','bundle_url'}
        or type(value['schema']) is not int or value['schema']!=1 or value['product']!=bundles.PRODUCT
        or value['name'] not in ('stable','preview') or value['key_id']!=key_id):
        raise ValueError('Invalid trusted update channel')
    bundles._https_url(value['bundle_url'])
    return value


def fetch_channel(root=Path('/')):
    root=bundles._device_root(root)
    # Do not hold the configuration lock during network I/O. Readers remain
    # available, writers/installers fail promptly on the shared update lock.
    with configuration_lock(root/'run/lock/dmr-updates.lock',timeout=10):
        base=bundles._under(root,'var/lib/dmr-updates')
        if any(os.path.lexists(base/name) for name in ('pending.json','job.json')):
            raise ValueError('Recover the application update first')
        channel=load_channel(root)
        base.mkdir(parents=True,exist_ok=True,mode=0o700)
        try:
            result=bundles.download_and_stage(channel['bundle_url'],root,allow_current=True)
            # Recheck the channel after the request; no authority or URL is
            # accepted from HTTP input or an unsigned network feed.
            if load_channel(root)!=channel:raise ValueError('Update channel changed')
            record={'schema':1,'ok':True,'version':result['version'],'sequence':result['sequence']}
            if result.get('no_update') is True:record['no_update']=True
            else:record['staged_id']=result['staged_id']
            _atomic_json(base/'fetch-result.json',record)
            return record
        except (OSError,ValueError):
            _atomic_json(base/'fetch-result.json',{'schema':1,'ok':False})
            raise ValueError('Channel download or verification failed') from None


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('/'))
    args=parser.parse_args()
    try:print(json.dumps(fetch_channel(args.root)))
    except (OSError,ValueError):raise SystemExit('Application download did not complete; inspect update status') from None

if __name__=='__main__':main()
