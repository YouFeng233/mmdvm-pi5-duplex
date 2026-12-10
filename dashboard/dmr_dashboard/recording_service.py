# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent bounded recorder. Never forwards packets or controls radio."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import pwd
import queue
import signal
import threading
import time
from .recording_audio import Decoder
from .recording_capture import Capture
from .recording_catalog import Catalog,RecordingPaused
from .recording_config import load,prepare,require_system_ready
from .recording_rpc import Server
from .recording_archiver import Archiver

def configuration_digest(config):
    value={**config,'previous':[item for item in config['previous'] if item['directory']!=config['directory']]}
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()

class Runtime:
    def __init__(self,catalog,*,capture_factory=Capture,decoder_factory=Decoder,clock=time.monotonic):
        self.catalog=catalog;self.capture_factory=capture_factory;self.clock=clock;self.decoder_factory=decoder_factory
        self.stop=threading.Event();self.frames=queue.Queue(maxsize=128)
        self.lock=threading.Lock();self.busy=0;self.capture_ready=False;self.worker_ready=False
        self.capture_error='';self.write_error='';self.maintenance_error='';self.dropped=0;self.kernel_stats=None;self.threads=[]
        archive_path=catalog.root/'run/dmr-recording/archive.lock'
        archive_path.parent.mkdir(mode=0o750,parents=True,exist_ok=True)
        self.archiver=Archiver([store for _,store in catalog.stores],archive_path,
                               enabled=catalog.config['nfs_enabled'],
                               maintenance_pause=catalog.root/'run/lock/dmr-recording-maintenance.json')
        from .recording_segments import Segments
        self.segments=Segments(catalog,catalog.authorized,decoder_factory)

    @contextmanager
    def io(self):
        with self.lock:self.busy+=1
        try:yield
        finally:
            with self.lock:self.busy-=1

    def _capture(self):
        while not self.stop.is_set():
            try:
                with self.capture_factory() as tap:
                    with self.lock:self.capture_ready=True;self.capture_error=''
                    while not self.stop.is_set():
                        value=tap.receive()
                        if value is not None:
                            try:self.frames.put_nowait((*value,self.clock()))
                            except queue.Full:
                                with self.lock:self.dropped+=1
                        stats=tap.statistics()
                        if stats.get('available'):
                            with self.lock:
                                if self.kernel_stats is None:self.kernel_stats={'received_packets':0,'dropped_packets':0}
                                for key in self.kernel_stats:self.kernel_stats[key]+=stats[key]
            except Exception:
                with self.lock:self.capture_error='旁路采集暂不可用，录音已暂停；电台继续收发'
                logging.exception('Recording tap unavailable')
            finally:
                with self.lock:self.capture_ready=False
            self.stop.wait(5)

    def _write(self):
        with self.lock:self.worker_ready=True
        try:
            while not self.stop.is_set() or not self.frames.empty():
                try:item=self.frames.get(timeout=.2)
                except queue.Empty:
                    try:
                        with self.io():self.segments.expire(self.clock())
                    except Exception:
                        with self.lock:self.write_error='最近一次录音文件处理失败，请检查本地存储；电台继续收发'
                        logging.exception('Recording expiry failed')
                    continue
                try:
                    with self.io():self.segments.accept(*item)
                except RecordingPaused:
                    pass # Catalog owns the current admission warning.
                except Exception:
                    with self.lock:self.write_error='最近一次录音写入失败，请检查本地存储；电台继续收发'
                    logging.exception('Recording write failed')
                finally:self.frames.task_done()
        finally:
            try:
                with self.io():self.segments.close(self.clock())
            finally:
                with self.lock:self.worker_ready=False

    def _maintenance(self):
        while not self.stop.is_set():
            try:
                with self.io():result=self.catalog.cleanup()
                with self.lock:self.maintenance_error=''
                if result.get('more'):
                    self.stop.wait(.2);continue
            except Exception:
                with self.lock:self.maintenance_error='录音清理未完成，保留文件并稍后重试'
                logging.exception('Recording cleanup failed')
            self.catalog.maintenance_needed.wait(30);self.catalog.maintenance_needed.clear()

    def _archive(self):
        while not self.stop.is_set():
            self.archiver.tick()
            self.stop.wait(1)

    def start(self):
        targets=[self._maintenance,self._archive]
        if self.catalog.config['enabled']:
            decoder=self.decoder_factory();decoder.close() # Prove ABI readiness before advertising capture.
            targets += [self._capture,self._write]
        for target in targets:
            thread=threading.Thread(target=target,daemon=True);self.threads.append(thread);thread.start()

    def listing(self,**filters):return self.catalog.listing(**filters)
    def open_audio(self,identifier):return self.catalog.open_audio(identifier)
    def status(self):
        value=self.catalog.status();archive=self.archiver.status()
        with self.lock:
            ready=(not self.catalog.config['enabled'] or (self.capture_ready and self.worker_ready))
            return {**value,'ready':ready,'capture_ready':self.capture_ready,'queued_frames':self.frames.qsize(),
                    'busy_io':self.busy!=0 or archive['busy'],'archive_worker':archive,'application_queue_drops':self.dropped,'kernel_packet_statistics':self.kernel_stats,
                    'warning':self.catalog.warning or self.capture_error or self.write_error or self.maintenance_error or archive['warning'],
                    'configuration_digest':configuration_digest(self.catalog.config)}

    def close(self):
        self.stop.set();self.catalog.maintenance_needed.set()
        for thread in self.threads:thread.join(timeout=5)
        if any(thread.is_alive() for thread in self.threads):raise OSError('Recorder still finalizing local data')
        self.archiver.close()
        self.catalog.close()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('serve','prepare'),nargs='?',default='serve')
    parser.add_argument('--root',type=Path,default=Path('/'))
    parser.add_argument('--host-port',type=int,default=62032);parser.add_argument('--gateway-port',type=int,default=62031)
    args=parser.parse_args()
    fixture=args.root!=Path('/') and os.environ.get('DMR_RECORDING_TEST_ROOT')=='1'
    if (args.root!=Path('/') or (args.host_port,args.gateway_port)!=(62032,62031)) and not fixture:
        parser.error('Alternate roots and ports require an isolated test fixture')
    logging.basicConfig(level=logging.INFO,format='%(levelname)s %(message)s')
    if args.action=='prepare':print(json.dumps(prepare(args.root)));return
    expected=os.geteuid() if fixture else pwd.getpwnam('dmr-recorder').pw_uid
    if (not fixture and expected==0) or os.geteuid()!=expected:raise SystemExit('Run as the dedicated non-root recorder account')
    require_system_ready(args.root)
    catalog=Catalog(load(args.root),root=args.root)
    runtime=Runtime(catalog,capture_factory=lambda:Capture(args.host_port,args.gateway_port),
                    decoder_factory=lambda:Decoder(os.environ.get('DMR_AUDIO_LIBRARY') if fixture else None))
    path=args.root/'run/dmr-recording/service.sock';path.parent.mkdir(mode=0o750,parents=True,exist_ok=True)
    if os.path.lexists(path):
        info=path.lstat()
        import stat
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=expected:raise ValueError('Unexpected recording socket path')
        import socket
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as probe:
            if probe.connect_ex(str(path))==0:raise ValueError('Recording service already running')
        path.unlink()
    allowed={0,int(os.environ.get('DMR_RECORDING_TEST_WEB_UID',str(os.geteuid())))} if fixture else {0,pwd.getpwnam('dmr-dashboard').pw_uid}
    server=Server(path,runtime,allowed)
    def stop(*_):runtime.stop.set()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    server_thread=threading.Thread(target=server.serve_forever,daemon=True)
    try:
        runtime.start();server_thread.start();runtime.stop.wait()
    finally:
        if server_thread.is_alive():server.shutdown();server_thread.join(timeout=3)
        server.server_close()
        runtime.close();path.unlink(missing_ok=True)

if __name__=='__main__':main()
