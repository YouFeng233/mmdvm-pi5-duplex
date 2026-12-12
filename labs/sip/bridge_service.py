# SPDX-License-Identifier: GPL-2.0-or-later
"""Standalone dual-slot service for private, loopback-only integration networks."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import sys
from time import sleep

from air_frames import encode
from call_engine import CallEngine
from dmr_dashboard.sip_panel import read_file
from dmr_dashboard.sip_plan import OLD_RING, PRESET_FILE, local
from line import Line
from local_path import LocalPath
from media import ring
from peers import DECODER, LAB, LOCAL, isolated
from pickup import Pickup
from presets import Contacts
from subscriber import Subscriber


def config(directory, *, allow_presets=True):
    def unique(items):
        if len(items) != len(dict(items)):
            raise ValueError("Duplicate field")
        return dict(items)

    cfg = json.loads(read_file(directory/"bridge.json", 1024), object_pairs_hook=unique)
    if type(cfg) is not dict or set(cfg) != {"station","members","host","gateway","bridge"}:
        raise ValueError("Invalid bridge fields")
    members = cfg["members"]
    if type(members) is not list or not 1 <= len(members) <= 2:
        raise ValueError("Specify one or two radios")
    ids = [cfg["station"], *members]
    if any(type(i) is not int or not 1 <= i <= 16776415 or i == OLD_RING or local(i) for i in ids):
        raise ValueError("Invalid station or handset")
    # The repeater's HBP station field and a handset's RF source ID are
    # separate. Sharing them does not grant implicit membership.
    if len(set(members)) != len(members):
        raise ValueError("Handset IDs must be distinct")
    ports = [cfg[k] for k in ("host","gateway","bridge")]
    if (any(type(n) is not int or not 1024 <= n <= 65535 or n in (15062,15066,15068)
            for n in ports) or len(set(ports)) != 3):
        raise ValueError("Invalid or overlapping local ports")
    book = None
    if allow_presets:
        try:
            (directory/PRESET_FILE).lstat()
        except FileNotFoundError:
            pass
        else:
            book = Contacts.from_panel(directory,reserved=set(ids))
    policy = Pickup(*members, presets=book.aliases if book else None)
    return cfg, book, policy


def run(directory=None, *, profile=False):
    isolated()
    if "radio" in sys.modules:
        raise RuntimeError("Do not run inside the virtual handset process")
    os.umask(0o077)
    service = directory is None
    if service:
        from service_credentials import directories, inputs, verify_ports
        source,directory = directories()
        account,allow_presets = inputs(source)
        cfg,book,policy = config(source,allow_presets=allow_presets)
        verify_ports(cfg)
        if allow_presets and not book:
            raise ValueError("Preset permission requires a nonempty snapshot")
    else:
        cfg, book, policy = config(directory)
    stop = paused = False

    def signal_received(sig, _):
        nonlocal stop, paused
        if sig in (signal.SIGTERM, signal.SIGINT):
            stop = True
        else:
            paused = sig == signal.SIGUSR2

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1, signal.SIGUSR2):
        signal.signal(sig, signal_received)
    with ExitStack() as stack:
        path = LocalPath(stack, policy, cfg["station"], port=cfg["bridge"])
        path.host, path.gateway = (LOCAL,cfg["host"]), (LOCAL,cfg["gateway"])
        # Accept credentials only on a separate explicit path, never via argv,
        # bridge.json or a fallback to the installed subscriber.
        if profile or service:
            if not service:
                account = sys.stdin.buffer.read(2049)
            if len(account)>2048:
                raise ValueError("Oversized SIP profile")
            endpoint = Subscriber(stack, standby=True, contacts=book, account=account, profile_bridge=True)
            del account
        else:
            endpoint = Subscriber(stack, standby=True, contacts=book, external_fixture=True)
        line = Line(endpoint,directory)
        engine = CallEngine(stack,endpoint,path,policy,encode(map(ring,range(36))),
                            LAB/"air.so",DECODER,True)
        line.attach(engine)
        stack.callback(line.publish, "offline")
        stack.callback(line.cancel)
        while not stop:
            path.pump()
            # A disabled phone or failed subscriber must not interrupt ordinary
            # traffic or cause a direct Host-to-Gateway fallback.
            if endpoint.proc.poll() is not None:
                if line.calls:
                    line.online = False
                    line.cancel()
                line.publish("offline")
                path.uplink.clear()
            else:
                if paused and line.calls:
                    line.cancel()
                elif not paused and not line.calls:
                    line.attach(engine)
                if not line.calls:
                    path.uplink.clear()
                line.step()
            sleep(.004)


if __name__ == "__main__":
    if sys.argv[1:] == ["--credentials"]:
        run()
    elif len(sys.argv)==2 or (len(sys.argv)==3 and sys.argv[2]=="--profile"):
        run(Path(sys.argv[1]),profile=len(sys.argv)==3)
    else:
        raise SystemExit("Expected --credentials or private fixture directory and optional --profile")
