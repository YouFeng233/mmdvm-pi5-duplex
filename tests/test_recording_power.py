import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from dmr_dashboard.recording import power_ready,component_healthy
from dmr_dashboard.recording_config import DEFAULTS,load
from dmr_dashboard.recording_service import configuration_digest
from dmr_dashboard.recording_store import RecordingStore
from dmr_dashboard.recording_rpc import Server
from dmr_dashboard.recording_dmr import parse
from dmr_dashboard.power import recording_write_guard
from test_recording_dmr import packet

class RecordingPowerTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        folder=self.root/'etc/mmdvm-dmr';folder.mkdir(parents=True)
        self.config=folder/'recording.json';self.config.write_text(json.dumps({**DEFAULTS,'enabled':True,'channels':[{'slot':1,'target':9,'private':False,'direction':'RF'}]}))
        os.chmod(self.config,0o600)
        runtime=self.root/'run/dmr-recording';runtime.mkdir(parents=True)
        self.lock=self.root/'run/lock/dmr-recording-writes.lock'
        self.store=RecordingStore(self.root/'data',self.lock,wall=lambda:1700000000)
        self.queue=0;self.busy=False;test=self
        class Backend:
            def status(self):
                return {**test.store.status(),'ready':True,'queued_frames':test.queue,'busy_io':test.busy,'configuration_digest':configuration_digest(load(test.root))}
        self.server=Server(runtime/'service.sock',Backend(),{os.geteuid()})
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.identity=patch('dmr_dashboard.recording_rpc.recorder_uid',return_value=os.geteuid())
        self.identity.start()
    def tearDown(self):
        self.identity.stop();self.server.shutdown();self.server.server_close();self.thread.join()
        for h in list(self.store.active.values()):self.store.abort(h,'test_cleanup')
        self.store.close();self.temp.cleanup()
    def test_real_writer_and_queue_prevent_reboot_admission(self):
        self.assertTrue(power_ready(self.root))
        h=self.store.start(parse(packet()),'RF',0)
        self.store.write(h,bytes(960))
        self.assertFalse(power_ready(self.root))
        self.assertTrue(component_healthy(self.root)) # Healthy recovery is different from idle admission.
        with self.assertRaises(OSError):
            with recording_write_guard(self.root):pass
        self.store.finish(h,{'ended_reason':'ptt_release'})
        self.assertTrue(power_ready(self.root))
        with recording_write_guard(self.root):
            with self.assertRaises(BlockingIOError):self.store.start(parse(packet()),'RF',.1)
        self.queue=1;self.assertFalse(power_ready(self.root))
        self.queue=0;self.busy=True;self.assertFalse(power_ready(self.root))
    def test_offline_or_unrecognized_component_is_not_assumed_idle(self):
        self.config.write_text('{}');self.assertFalse(power_ready(self.root))
        self.config.write_text('{"format":1,"enabled":false}')
        self.server.shutdown();self.server.server_close();self.thread.join()
        self.assertFalse(power_ready(self.root))
