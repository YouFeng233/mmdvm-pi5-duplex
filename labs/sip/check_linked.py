# SPDX-License-Identifier: GPL-2.0-or-later
"""Create isolated service snapshots without any real phone or handsets."""
import json
import os
from pathlib import Path
import subprocess
import sys

from dmr_dashboard.sip_plan import PHONE,PRESET_FILE
from dmr_dashboard.sip_route import MARKER
from peers import isolated
from voice_link import LINE,RADIO


def spawn(stack, tmp, specs, account, *, outgoing=True):
    isolated()
    grant = b"presets-v1\n" if outgoing else b"inbound-v1\n"

    def start(role, script):
        runtime = tmp/role
        creds = tmp/("creds-"+role)
        for directory in (runtime,creds):
            directory.mkdir(mode=0o700)
        inputs = {"sip-route-v1":MARKER, "sip-policy":grant,
                  "bridge.json":json.dumps(specs).encode()}
        if role == LINE:
            inputs["sip-line"] = account
            if outgoing:
                inputs[PRESET_FILE] = json.dumps({str(PHONE):"0491570006"}).encode()
        for key,data in inputs.items():
            (creds/key).write_bytes(data)
            (creds/key).chmod(0o600)
        return subprocess.Popen([sys.executable,"-B","-u",str(Path(__file__).with_name(script)),"--test"],
                env=dict(os.environ,CREDENTIALS_DIRECTORY=str(creds),RUNTIME_DIRECTORY=str(runtime)),
                stdin=subprocess.DEVNULL)

    guard = start(RADIO,"linked_guard.py")
    def stop():
        if guard.poll() is None:
            guard.terminate()
            guard.wait(timeout=8)
    stack.callback(stop)
    return guard, start(LINE,"linked_line.py"), tmp/LINE
