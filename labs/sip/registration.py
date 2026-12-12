# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise a full register/expire cycle against the private digest fixture."""
from contextlib import ExitStack
import subprocess
import time
from peers import Registrar, LAB, isolated

if __name__ == "__main__":
    isolated()
    with ExitStack() as stack:
        reg = Registrar(stack, 15068)
        proc = subprocess.Popen([str(LAB/"subscriber"), "--fixture"], stdin=subprocess.PIPE)
        try:
            proc.stdin.write(b"radio\nisolated-test-fixture\n")
            proc.stdin.close()
            deadline = time.monotonic()+22
            while proc.poll() is None:
                assert time.monotonic() < deadline
                reg.pump()
                time.sleep(.01)
            assert not proc.returncode and reg.released == {"radio"} and not reg.registered
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
