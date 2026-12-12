#!/usr/bin/env python3
"""Offline ARM64 duplex RF -> actual Host -> actual Gateway -> fake master test.
Run in a fresh Docker container with --network none. Only private PTYs and loopback
sockets are used. No physical UART, RF transmission, or BrandMeister connection.
"""
import argparse, hashlib, json, os, platform, pty, select, signal, socket
import struct, subprocess, sys, tarfile, tempfile, time
from datetime import datetime, timezone
from pathlib import Path
PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT/'dashboard'))
from dmr_dashboard.settings import render, validate

ALLOWED, BLOCKED, STATION = 1000001, 1000002, 1000999
PASSWORD = b'test-only-secret'

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]

class Scenario:
    def __init__(self, root, binaries, encoder, shim, enabled, config_transform=None, process_environment=None, *, sip_route=False):
        self.root, self.encoder, self.enabled = root, encoder, enabled
        root.mkdir()
        self.master, self.slave = pty.openpty()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', 0))
        self.pending = b''
        self.mode, self.tx, self.configured = 0, False, False
        self.authenticated, self.registered, self.peer = False, False, None
        self.uplink, self.board, self.checks, self.downlink = [], [], [], []
        self.commands = []
        hp, gp = free_port(), free_port()
        while gp == hp:
            gp = free_port()
        if sip_route:
            hp, gp = 62032, 62031
        cfg = render(validate(dict(callsign='TEST1', dmr_id=STATION,
            network_enabled=True, master='127.0.0.1',
            master_port=self.sock.getsockname()[1], hotspot_password=PASSWORD.decode(),
            rf_whitelist_enabled=enabled, rf_whitelist_ids=[ALLOWED],
            uart_port='/dev/ttyAMA99')), sip_route=sip_route)
        (root/'users.csv').write_text('Radio ID,Callsign,First Name,Last Name,City,State,Country\n')
        self.processes, self.logs = [], []
        for name, binary in [('Host', 'MMDVM-Host'), ('Gateway', 'DMRGateway')]:
            text = cfg[name+'.ini'].replace('/dev/ttyAMA99', os.ttyname(self.slave))
            text = text.replace('LocalPort=62032', 'LocalPort='+str(hp))
            text = text.replace('GatewayPort=62031', 'GatewayPort='+str(gp))
            text = text.replace('RptPort=62032', 'RptPort='+str(hp))
            text = text.replace('LocalPort=62031', 'LocalPort='+str(gp))
            text = text.replace('Debug=0', 'Debug=1')
            text = text.replace('/var/lib/dmr-ids/current/users.csv', str(root/'users.csv'))
            if config_transform is not None: text=config_transform(name,text)
            path = root/(name+'.ini'); path.write_text(text)
            log = (root/(name+'.log')).open('wb'); self.logs.append(log)
            self.processes.append(subprocess.Popen([str(binaries/binary), str(path)],
                stdout=log, stderr=subprocess.STDOUT,
                env={**os.environ, **(process_environment or {}), 'LD_PRELOAD':str(shim)}))

    def packet(self, command, payload=b''):
        os.write(self.master, bytes([0xe0, len(payload)+3, command])+payload)

    def status(self):
        self.packet(1, bytes([2, self.mode, int(self.tx), 0, 100, 100, 0]))

    def pump(self, seconds):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            assert all(p.poll() is None for p in self.processes), 'Host/Gateway exited'
            ready, _, _ = select.select([self.master, self.sock], [], [], min(.05, max(0,end-time.monotonic())))
            if self.master in ready:
                self.pending += os.read(self.master, 8192)
                while len(self.pending) >= 3:
                    assert self.pending[0] == 0xe0, 'Invalid modem packet prefix'
                    size = self.pending[1]
                    assert size >= 3
                    if len(self.pending) < size: break
                    frame, self.pending = self.pending[:size], self.pending[size:]
                    cmd, body = frame[2], frame[3:]
                    self.commands.append(frame)
                    if cmd == 0:
                        self.packet(0, b'\x01MMDVM_HS_Dual_Hat integration-test')
                    elif cmd == 1: self.status()
                    elif cmd == 4:
                        assert struct.unpack_from('<I',frame,13)[0] == 433000000
                        self.packet(0x70, bytes([cmd]))
                    elif cmd == 2:
                        self.configured = True
                        self.packet(0x70, bytes([cmd]))
                    elif cmd == 3:
                        self.mode = body[0]
                        self.packet(0x70, bytes([cmd])); self.status()
                    elif cmd == 0x1d:
                        self.tx = bool(body[0]); self.status()
                    elif cmd in (0x18,0x1a): self.board.append(frame)
                    else: self.packet(0x70, bytes([cmd]))
            if self.sock in ready:
                data, peer = self.sock.recvfrom(4096)
                assert peer[0] == '127.0.0.1'
                self.peer = peer
                if data.startswith(b'RPTL'):
                    self.sock.sendto(b'RPTACK\x01\x02\x03\x04', peer)
                elif data.startswith(b'RPTK'):
                    assert data[8:] == hashlib.sha256(b'\x01\x02\x03\x04'+PASSWORD).digest()
                    self.authenticated = True
                    self.sock.sendto(b'RPTACK'+data[4:8], peer)
                elif data.startswith((b'RPTC', b'RPTO')):
                    assert self.authenticated
                    self.registered = True
                    self.sock.sendto(b'RPTACK'+data[4:8], peer)
                elif data.startswith(b'RPTPING'):
                    self.sock.sendto(b'MSTPONG'+data[7:11], peer)
                elif data.startswith(b'DMRD'):
                    assert self.registered and len(data) == 55
                    self.uplink.append(data)

    def frame(self, kind, src, dst=91, dtype=1):
        frame = subprocess.check_output([str(self.encoder),kind,str(src),str(dst),str(dtype)])
        assert len(frame)==33
        return frame

    def wake(self, src):
        self.packet(0x18,b'\xc3'+self.frame('wake',src))
        self.pump(.4)

    def call(self, src, slot):
        cmd = 0x18 if slot == 1 else 0x1a
        before = len(self.uplink)
        self.packet(cmd,b'\x41'+self.frame('lc',src)); self.pump(.1)
        self.packet(cmd,b'\x20'+self.frame('voice',src)); self.pump(.1)
        self.packet(cmd,b'\x42'+self.frame('lc',src,dtype=2)); self.pump(.4)
        # Real firmware reports loss of RF sync after a burst. In particular, a
        # rejected header followed by audio sync enters late-entry listening
        # until this event; a terminator without an accepted LC does not end it.
        self.packet(cmd+1); self.pump(.2)
        frames = self.uplink[before:]
        expected = not self.enabled or src == ALLOWED
        assert bool(frames) == expected, f'ID {src} slot {slot}: got {len(frames)}, allow={expected}'
        if expected:
            assert all(int.from_bytes(f[5:8],'big') == src for f in frames)
            assert all((2 if f[15]&0x80 else 1) == slot for f in frames)
            assert any(f[15]&0x3f == 0x21 for f in frames), 'Missing forwarded voice LC header'
            assert any(f[15]&0x3f == 0x22 for f in frames), 'Missing forwarded terminator'
            assert any(f[15]&0x3f == 0x10 for f in frames), 'Missing forwarded audio-sync burst'
        self.checks.append(dict(source_id=src,slot=slot,expected_allowed=expected,master_frames=len(frames)))

    def network_call(self, slot):
        # Same unlisted source must still be audible on BM downlink.
        self.pump(3.5)
        before_board, before_uplink = len(self.board), len(self.uplink)
        for seq, (kind, dtype, flags) in enumerate((('lc',1,0x21),('voice',0,0x10),('lc',2,0x22))):
            packet = b'DMRD'+bytes([seq])+BLOCKED.to_bytes(3,'big')+(91).to_bytes(3,'big')
            packet += STATION.to_bytes(4,'big')+bytes([flags|(0x80 if slot==2 else 0)])
            packet += struct.pack('<I',0x12340000+slot)+self.frame(kind,BLOCKED,dtype=dtype)+b'\x00\x00'
            assert len(packet)==55
            self.sock.sendto(packet,self.peer);self.pump(.08)
        self.pump(1.2)
        command = 0x18 if slot==1 else 0x1a
        frames = [f for f in self.board[before_board:] if f[2]==command]
        decoded = [subprocess.check_output([str(self.encoder),'decode','0','0','1'],input=f[4:37]).decode().strip() for f in frames]
        decoded = [line for line in decoded if line]
        assert decoded, 'No decoded network header reached virtual duplex board'
        assert all(line==f'{BLOCKED} 91' for line in decoded), decoded
        assert len(self.uplink)==before_uplink, 'Network downlink was reflected upstream'
        self.downlink.append(dict(source_id=BLOCKED,slot=slot,board_headers=len(decoded),decoded_source_and_target_verified=True,no_upstream_reflection=True))

    def close(self):
        for p in self.processes:
            if p.poll() is None: p.send_signal(signal.SIGTERM)
        for p in self.processes:
            try: p.wait(timeout=4)
            except subprocess.TimeoutExpired: p.kill();p.wait()
        for log in self.logs: log.close()
        self.sock.close();os.close(self.master);os.close(self.slave)

    def run(self):
        try:
            until = time.monotonic()+20
            while not (self.configured and self.registered):
                assert time.monotonic()<until, 'Startup timeout'
                self.pump(.1)
            self.pump(.5)
            if self.enabled:
                self.wake(BLOCKED)
                assert not self.tx and not self.uplink, 'Blocked source woke idle duplex host'
            wake_source = ALLOWED if self.enabled else BLOCKED
            self.wake(wake_source)
            assert self.tx, 'Allowed source did not wake duplex host'
            for slot in (1,2):
                for src in (ALLOWED, BLOCKED, STATION): self.call(src,slot)
            for slot in (1,2): self.network_call(slot)
            if self.enabled:
                log=(self.root/'Host.log').read_text()
                assert f'Invalid Downlink Activate received from {BLOCKED}' in log
                for slot in (1,2):
                    for src in (BLOCKED,STATION):
                        assert f'DMR Slot {slot}, RF user {src} rejected' in log
            return dict(whitelist_enabled=self.enabled,authenticated=self.authenticated,
                idle_blocked_wakeup_rejected=True if self.enabled else None,wake_source_id=wake_source,wake_started_duplex_tx=True,
                checks=self.checks,downlink=self.downlink)
        finally:
            self.close()
            if sys.exc_info()[0] is not None:
                diagnostic=dict(board=[f.hex() for f in self.board],uplink=[f.hex() for f in self.uplink],mode=self.mode,tx=self.tx)
                for name in ('Host','Gateway'):
                    diagnostic[name]=(self.root/(name+'.log')).read_text(errors='replace')
                (DIAGNOSTICS/'forwarding-failure.json').write_text(json.dumps(diagnostic,indent=2))

def main(scenario_factory=Scenario):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-bundle',type=Path,required=True)
    p.add_argument('--binaries',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    global DIAGNOSTICS
    DIAGNOSTICS=a.output.parent
    DIAGNOSTICS.mkdir(parents=True,exist_ok=True)
    a.output.unlink(missing_ok=True)
    assert {p.name for p in Path('/sys/class/net').iterdir()}=={'lo'}, 'Requires fresh Docker --network none isolation'
    lock=json.loads((PROJECT/'upstream.lock.json').read_text())
    manifest=json.loads((a.source_bundle/'source-manifest.json').read_text())
    build=json.loads((a.binaries/'build-result.json').read_text())
    for key in ('host','gateway'):
        item=build['projects'][key]
        assert item['commit']==lock[key]['commit']
        assert digest(a.binaries/item['binary'])==item['sha256']
    assert digest(PROJECT/'patches/host-dmr-only.patch')==build['host_patch_sha256']
    archive=a.source_bundle/('host-'+lock['host']['commit']+'.tar.gz')
    assert digest(archive)==manifest['sha256'][archive.name]
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        with tarfile.open(archive) as t:t.extractall(root,filter='data')
        source=next(x for x in root.iterdir() if x.is_dir())
        subprocess.run(['git','apply',str(PROJECT/'patches/host-dmr-only.patch')],cwd=source,check=True)
        encoder=root/'encoder'
        deps=['DMRFullLC','DMRLC','DMRSlotType','DMRCSBK','BPTC19696','Hamming','RS129','Golay2087','CRC','Sync','Utils']
        subprocess.run(['g++','-std=c++17','-O0','-I'+str(source),
            str(PROJECT/'scripts/test-fixtures/dmr-frame-encoder.cpp'),
            *[str(source/(s+'.cpp')) for s in deps],'-o',str(encoder)],check=True)
        shim=root/'pty.so'
        subprocess.run(['gcc','-shared','-fPIC',str(PROJECT/'scripts/test-fixtures/pty-modem-lines.c'),'-ldl','-o',str(shim)],check=True)
        brokerlog=(root/'broker.log').open('wb')
        broker=subprocess.Popen(['mosquitto','-p','1883'],stdout=brokerlog,stderr=subprocess.STDOUT)
        try:
            time.sleep(.3);assert broker.poll() is None
            results=[scenario_factory(root/str(enabled),a.binaries,encoder,shim,enabled).run() for enabled in (True,False)]
        finally:
            broker.terminate();broker.wait(timeout=5);brokerlog.close()
        report=dict(passed=True,checked_utc=datetime.now(timezone.utc).isoformat(),architecture=platform.machine(),network_interfaces=['lo'],host_patch_sha256=build['host_patch_sha256'],host=build['projects']['host'],
            gateway=build['projects']['gateway'],scenarios=results,modem_receive_end_notifications=True,physical_radio_accessed=False,
            real_brandmeister_accessed=False,scope='Actual ARM64 binaries, duplex PTY modem and authenticated loopback fake master; no physical RF verification.')
        a.output.parent.mkdir(parents=True,exist_ok=True)
        a.output.write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report))
if __name__=='__main__': main()
