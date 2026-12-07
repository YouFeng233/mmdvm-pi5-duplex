"""Official BM directory and cached ICMP measurements made on this machine."""
import concurrent.futures
import copy
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.request import urlopen

SEED = Path(__file__).with_name('masters-seed.json')
API = 'https://api.brandmeister.network/v2/master'


def directory(items):
    if not isinstance(items, list) or len(items) > 1000:
        raise ValueError('invalid master directory')
    result = {}
    for item in items:
        try:
            mid = int(item['id'])
            address = ipaddress.ip_address(item['address'])
            country = str(item.get('country', ''))[:2].upper()
            if not 1000 <= mid <= 9999 or not address.is_global:
                continue
            result[mid] = {'id': mid, 'country': country, 'address': str(address),
                           'host': str(mid) + '.master.brandmeister.network'}
        except (KeyError, ValueError, TypeError):
            continue
    if not result:
        raise ValueError('empty public master directory')
    return list(result.values())


def measure(item):
    # Only directory-validated public IPs, never a user supplied host or URL.
    address = str(ipaddress.ip_address(item['address']))
    if not ipaddress.ip_address(address).is_global:
        raise ValueError('non-public target')
    at = time.time()
    try:
        result = subprocess.run(['ping', '-n', '-c', '2', '-W', '1', address],
            capture_output=True, text=True, timeout=4, env={**os.environ, 'LC_ALL': 'C'})
        match = re.search(r'=\s*[\d.]+/([\d.]+)/', result.stdout)
        if match:
            return {**item, 'latency_ms': round(float(match[1]), 1), 'probe': 'ok', 'measured': at}
        return {**item, 'latency_ms': None, 'probe': 'no_reply' if result.returncode == 1 else 'unavailable', 'measured': at}
    except (OSError, subprocess.TimeoutExpired):
        return {**item, 'latency_ms': None, 'probe': 'unavailable', 'measured': at}


class Masters:
    def __init__(self, cache=None):
        self.cache = Path(cache) if cache else None
        self.lock = threading.Lock()
        self.rows = directory(json.loads(SEED.read_text(encoding='utf-8')))
        self.updated = None
        self.measuring = False
        self.directory_source = 'bundled'
        if self.cache:
            try:
                cached = json.loads(self.cache.read_text(encoding='utf-8'))
                clean = directory(cached['masters'])
                old = {r['id']: r for r in cached['masters']}
                self.rows = [{**r, **{k: old[r['id']].get(k) for k in ('latency_ms','probe','measured')}} for r in clean]
                self.updated = cached.get('updated')
            except (OSError, ValueError, KeyError, TypeError):
                pass

    def snapshot(self):
        with self.lock:
            return {'masters': copy.deepcopy(self.rows), 'updated': self.updated,
                    'measuring': self.measuring, 'directory_source': self.directory_source,
                    'method': 'ICMP from this Pi; no reply does not mean DMR unavailable'}

    def run(self, stop):
        next_directory = 0
        while not stop.is_set():
            if time.time() >= next_directory:
                try:
                    with urlopen(API, timeout=12) as response:
                        raw = response.read(256001)
                    if len(raw) > 256000:
                        raise ValueError('directory too large')
                    rows = directory(json.loads(raw))
                    with self.lock:
                        self.rows = rows
                        self.directory_source = 'official_api'
                    next_directory = time.time() + 86400
                except (OSError, ValueError):
                    next_directory = time.time() + 300
            with self.lock:
                self.measuring = True
                rows = copy.deepcopy(self.rows)
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    measured = list(pool.map(measure, rows))
                with self.lock:
                    self.rows = measured
                    self.updated = time.time()
                if self.cache:
                    try:
                        temporary = self.cache.with_suffix('.tmp')
                        temporary.write_text(json.dumps(self.snapshot()), encoding='utf-8')
                        temporary.replace(self.cache)
                    except OSError:
                        pass
            finally:
                with self.lock:
                    self.measuring = False
            stop.wait(300)
