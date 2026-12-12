# SPDX-License-Identifier: GPL-2.0-or-later
"""Pass the isolated public leg through the actual loopback tap and DMR decoder."""
from collections import Counter
from pathlib import Path
import subprocess
import sys
from time import monotonic

from dmr_dashboard.recording_audio import Decoder
from dmr_dashboard.recording_capture import Capture
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.recording_segments import Segments
from dmr_dashboard.sip_route import reserved
from peers import DECODER, isolated


class CounterSink:
    """Keep byte counts only. No file, network, audio buffer or replay."""
    def __init__(self):
        self.done = Counter()

    def start(self, packet, direction, now):
        return [(packet.slot,packet.target,direction),0]

    def write(self, handle, pcm):
        handle[1] += len(pcm)

    def finish(self, handle, meta):
        assert handle[1] >= 3*960
        self.done[handle[0]] += 1

    def abort(self, handle, reason):
        raise AssertionError(reason)


def run(*, linked=False):
    isolated()
    expected = {(s,t,d) for s,t in ((1,91),(2,46001)) for d in ("RF","NET")}
    sink = CounterSink()
    authorized = {(s,t,False,d) for s,t,d in expected}
    segments = Segments(sink,authorized,lambda: Decoder(DECODER))
    with Capture() as tap:
        cmd = ["/usr/bin/setpriv","--inh-caps=-all","--ambient-caps=-all","--no-new-privs",
               sys.executable,"-B","-u",str(Path(__file__).with_name("check_service.py"))]
        if linked:
            cmd.append("--linked")
        with subprocess.Popen(cmd) as child:
            while True:
                value = tap.receive()
                if value is None:
                    if child.poll() is not None:
                        break
                    continue
                raw,direction = value
                packet = parse(raw)
                assert not reserved(packet) and not packet.private
                assert (packet.slot,packet.target,direction) in expected
                segments.accept(raw,direction,monotonic())
            assert child.returncode == 0
        stats = tap.statistics()
        assert stats["available"] and stats["dropped_packets"] == 0
    segments.close(monotonic())
    counts = Counter(expected)
    if linked:
        # The separate filter still forwards one public call after SIP exits.
        counts[(1,91,"RF")] += 1
    assert sink.done == counts, sink.done
    print("Passive capture: RF and NET decoded on each slot; zero phone frames, zero drops")


if __name__ == "__main__":
    run()
    run(linked=True)
