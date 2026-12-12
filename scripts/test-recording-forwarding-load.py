#!/usr/bin/env python3
"""Offline paired benchmark for an installed DMR Desk build on a Pi.

Run only in a disposable private network + private device namespace, as a
non-root account with CAP_NET_RAW. See docs/validation/recording-pi-paired.md.
No board, live Host ports, radio credentials or existing recording files needed.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
APP = Path('/opt/dmr-dashboard')
NATIVE = APP / 'dmr_dashboard/native'
sys.path.insert(0, str(APP))

# Fixed clear test frames from test-fixtures/dmr-frame-encoder.cpp.
# wake 1000001 91 1, voice 1000001 91 0, lc {1000001,1000002} 91 {1,2}
WAKE, SYNC, RF_START, RF_END, NET_START, NET_END = map(bytes.fromhex, (
    '038583a00a681650220865f0c46d5d7f77fd757e33b2193801d844400cc045a12e',
    'b9e881526173002a6bb9e8815267f7d5dd57dfd173002a6bb9e881526173002a6b',
    '02670c5819c01d7875d075a0046d5d7f77fd757e31cc03a804e00b8051c142832d',
    '02080c8c19701d0075a0750004ad5d7f77fd757964d80090038007c059c15b831e',
    '02f20dc819d81d60711061e0046d5d7f77fd757e337401e805200bc040815a0365',
    '029d0d1c19681d187160614004ad5d7f77fd7579666002d0024007804881430356',
))
VECTOR_SHA = '31778d38259bce0d3114ecb3e5a8dfca745b7b98b28d05a8ee3ed2acb08db8b8'
COUNT = 180


def guard():
    if not __debug__ or os.geteuid() == 0 or socket.if_nameindex() != [(1, 'lo')]:
        raise RuntimeError('Requires isolated loopback and a non-root test account')
    if not os.path.ismount('/etc/mmdvm-dmr') or any(Path('/etc/mmdvm-dmr').iterdir()):
        raise RuntimeError('Requires a separate empty /etc/mmdvm-dmr mount')
    if any(Path('/dev').glob('ttyAMA*')) or any(Path('/dev').glob('ttyUSB*')):
        raise RuntimeError('Physical ports must be hidden')


def worker(root, enabled, hp, gp):
    from dmr_dashboard.recording_catalog import Catalog
    from dmr_dashboard.recording_capture import Capture
    from dmr_dashboard.recording_config import DEFAULTS
    from dmr_dashboard.recording_service import Runtime
    lock = root / 'run/lock/dmr-recording-writes.lock'
    lock.parent.mkdir(parents=True)
    lock.touch(exist_ok=False)
    config = dict(DEFAULTS, enabled=enabled, channels=[
        dict(slot=s, target='*', private=False, direction=d)
        for s in (1, 2) for d in ('RF', 'NET')])
    with closing(Runtime(Catalog(config, root=root),
                         capture_factory=lambda: Capture(hp, gp))) as rt:
        rt.start()
        deadline = time.monotonic() + 4
        while not rt.status()['ready']:
            assert time.monotonic() < deadline, 'Capture failed to start'
            time.sleep(.02)
        print('ready', flush=True)
        for command in sys.stdin:
            if command.strip() == 'time':
                print(time.process_time_ns(), flush=True)
            else:
                s = rt.status()
                assert s['ready'] and not s['warning'], s['warning']
                result = {k: s[k] for k in ('active_writers', 'queued_frames',
                          'kernel_packet_statistics', 'application_queue_drops')}
                result['calls'] = [{k: m[k] for k in ('slot', 'direction', 'audio_seconds',
                                    'ended_reason', 'missing_packets', 'erased_frames')}
                                   for m in rt.listing()['items']]
                print(json.dumps(result), flush=True)


def signal(payload, index):
    # Preserve the 216 AMBE bits and fill the sync or clear EMB field.
    middle = SYNC if not index else bytes.fromhex('00' * 13 + '01100000000e20' + '00' * 13)
    bits = int.from_bytes(payload, 'big')
    mask = (1 << 108) - 1
    field = int.from_bytes(middle, 'big') & (((1 << 48) - 1) << 108)
    return (((bits >> 108) << 156) | field | (bits & mask)).to_bytes(33, 'big')


def sample(procs):
    memory, ticks, writes = [], [], []
    for proc in procs:
        base = Path('/proc') / str(proc.pid)
        stat = (base / 'stat').read_text().split()
        ticks.append(int(stat[13]) + int(stat[14]))
        info = (base / 'smaps_rollup').read_text().splitlines()
        memory.append({line.split(':')[0]: int(line.split()[1]) for line in info
                       if line.startswith(('Pss:', 'Rss:'))})
        writes.append(int(re.search(r'^write_bytes: (\d+)', (base / 'io').read_text(), re.M)[1]))
    temp = int(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000
    rpm = int(next(Path('/sys/class/hwmon').glob('*/fan1_input')).read_text())
    return dict(memory=memory, ticks=ticks, writes=writes, temp=temp, rpm=rpm)


def ask(proc, command):
    proc.stdin.write(command + '\n')
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())


def run_pair(s, root, enabled, voices, rf_slot):
    from dmr_dashboard.recording_audio import split_burst
    ini = (s.root / 'Host.ini').read_text()
    hp, gp = [int(re.search(r'^' + k + r'=(\d+)', ini, re.M)[1])
              for k in ('LocalPort', 'GatewayPort')]
    args = [sys.executable, '-IB', __file__, 'worker', str(root), str(int(enabled)), str(hp), str(gp)]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        assert proc.stdout.readline().strip() == 'ready'
        s.packet(0x18, b'\xc3' + WAKE)
        s.pump(.4)
        assert s.tx and s.registered and s.authenticated
        streams = [[], []]
        cmd = 0x18 if rf_slot == 1 else 0x1a
        net_cmd = 0x1a if rf_slot == 1 else 0x18
        net_base = (1000002).to_bytes(3, 'big') + (91).to_bytes(3, 'big') + (1000999).to_bytes(4, 'big')
        procs = [*s.processes, proc]
        samples = [sample(procs)]
        start_cpu = ask(proc, 'time')
        start = time.monotonic()
        lag = []
        for n in range(COUNT + 2):
            deadline = start + n * .06
            s.pump(max(0, deadline - time.monotonic()))
            lag.append(time.monotonic() - deadline)
            if n in (0, COUNT + 1):
                rf, net = (RF_START, NET_START) if not n else (RF_END, NET_END)
                rf_flag, net_flag = (0x41, 0x21) if not n else (0x42, 0x22)
            else:
                i = (n - 1) % 6
                rf_flag, net_flag = i or 0x20, i or 0x10
                for j in range(2):
                    streams[j].append(voices[(n - 1 + j * 17) % len(voices)])
                rf, net = [signal(stream[-1], i) for stream in streams]
            s.packet(cmd, bytes([rf_flag]) + rf)
            datagram = (b'DMRD' + bytes([n]) + net_base + bytes([net_flag | (128 if rf_slot == 1 else 0)])
                        + b'\x12\x34\x56\x78' + net + bytes(2))
            s.sock.sendto(datagram, s.peer)
            if n and n % 30 == 0:
                samples.append(sample(procs))
        s.pump(.35)
        s.packet(cmd + 1)
        s.pump(1.15)
        elapsed = time.monotonic() - start
        cpu_ns = ask(proc, 'time') - start_cpu
        samples.append(sample(procs))
        stats = ask(proc, 'result')
        proc.stdin.close()
        assert proc.wait(timeout=5) == 0
        first, last = samples[0], samples[-1]
        assert all(bool(p[15] & 128) == (rf_slot == 2) for p in s.uplink)
        assert any(p[15] & 63 == 33 for p in s.uplink) and any(p[15] & 63 == 34 for p in s.uplink)
        up = [b''.join(split_burst(p[20:53])) for p in s.uplink if not p[15] & 32]
        board = [b''.join(split_burst(p[4:37])) for p in s.board if p[2] == net_cmd]
        down = [p for p in board if p in voices]
        hz = os.sysconf('SC_CLK_TCK')
        return dict(enabled=enabled, rf_slot=rf_slot, seconds=round(elapsed, 4),
                    max_send_lag_ms=round(max(lag) * 1000, 2), uplink=len(up), downlink=len(down),
                    ordered_equal=[up == streams[0], down == streams[1]],
                    board_total=len(board), tap=stats,
                    cpu_percent=[round(100 * (b - a) / (elapsed * hz), 3)
                                 for a, b in zip(first['ticks'][:2], last['ticks'][:2])]
                                + [round(cpu_ns / 1e7 / elapsed, 3)],
                    write_bytes=[b - a for a, b in zip(first['writes'], last['writes'])],
                    max_pss_kib=[max(m['memory'][i]['Pss'] for m in samples) for i in range(3)],
                    max_rss_kib=[max(m['memory'][i]['Rss'] for m in samples) for i in range(3)],
                    mean_temp_c=round(sum(m['temp'] for m in samples) / len(samples), 2),
                    mean_rpm=round(sum(m['rpm'] for m in samples) / len(samples)))


def main():
    scenario = runpy.run_path(str(HERE / 'test-rf-forwarding.py'))['Scenario']
    fixtures = HERE / 'test-fixtures'
    data = (fixtures / 'synthetic-voice.ambe').read_bytes()
    assert hashlib.sha256(data).hexdigest() == VECTOR_SHA
    voices = [data[i:i+27] for i in range(0, len(data), 27)]
    with tempfile.TemporaryDirectory(dir='/var/tmp') as tmp:
        base = Path(tmp)
        shim = base / 'pty.so'
        subprocess.run(['gcc', '-shared', '-fPIC', str(fixtures / 'pty-modem-lines.c'),
                        '-ldl', '-o', str(shim)], check=True)
        for run, (rf, enabled) in enumerate([(2, False), (2, True), (1, True), (1, False)]):
            path = base / str(run)
            with closing(scenario(path, NATIVE, None, shim, False,
                                  config_transform=lambda name, ini: ini.replace('Debug=1', 'Debug=0'))) as s:
                deadline = time.monotonic() + 20
                while not (s.configured and s.registered):
                    assert time.monotonic() < deadline, 'Virtual device startup timed out'
                    s.pump(.1)
                s.pump(.5)
                result = run_pair(s, path / 'recorder', enabled, voices, rf)
            result['queue_overflows'] = (path / 'Host.log').read_text().count('overflow in the DMR slot')
            print(json.dumps(result, separators=(',', ':')), flush=True)
            assert all(result['ordered_equal'])
            assert not result['queue_overflows']
            tap = result['tap']
            assert not (tap['active_writers'] or tap['queued_frames'] or tap['application_queue_drops'])
            assert tap['kernel_packet_statistics'] == (
                {'received_packets': 2 * (COUNT + 2), 'dropped_packets': 0} if enabled else None)
            calls = result['tap']['calls']
            assert {(m['slot'], m['direction']) for m in calls} == (
                {(rf, 'RF'), (3-rf, 'NET')} if enabled else set())
            assert len(calls) == (2 if enabled else 0)
            assert all(m['audio_seconds'] == COUNT * 60 / 1000 and not m['missing_packets']
                       and m['ended_reason'] == 'ptt_release' for m in calls)


if __name__ == '__main__':
    guard()
    if len(sys.argv) == 6 and sys.argv[1] == 'worker':
        worker(Path(sys.argv[2]), bool(int(sys.argv[3])), int(sys.argv[4]), int(sys.argv[5]))
    else:
        main()
