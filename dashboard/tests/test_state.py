import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timezone
from dmr_dashboard.state import State

class TelemetryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1800000000
        self.state = State(Path(self.tmp.name) / "test.sqlite", clock=lambda: self.now)
    def tearDown(self):
        self.state.close()
        self.tmp.cleanup()
    def send(self, slot, action, at=None, **extra):
        payload = {"slot": slot, "action": action,
                   "timestamp": datetime.fromtimestamp(at or self.now, timezone.utc).isoformat()}
        if action in ("start", "late_entry"):
            payload.update(src_id=1000001, dst_id=91, src_info="TEST1", source="network", group="yes")
        payload.update(extra)
        return self.state.ingest("dmr-host/json", json.dumps({"DMR": payload}))
    def test_modem_problem_keeps_handshake_identity_and_clears_on_success(self):
        self.state.ingest('dmr-host/json',json.dumps({'Modem':{'description':'legacy-test','protocol':1,'open':False}}))
        self.state.ingest('dmr-host/json',json.dumps({'Modem':{'open':False,'problem':'freq'}}))
        self.assertEqual(self.state.modem['description'],'legacy-test')
        self.assertEqual(self.state.modem['problem'],'freq')
        self.state.ingest('dmr-host/json',json.dumps({'Modem':{'open':True}}))
        self.assertNotIn('problem',self.state.modem)

    def test_two_slots_independent_and_deduplicated(self):
        self.assertTrue(self.send(1, "start"))
        self.assertTrue(self.send(2, "start", src_id=1000002))
        self.assertFalse(self.send(1, "start"))
        self.now += 10
        self.send(1, "end", duration=9.8, loss=2, ber=0.3)
        snap = self.state.snapshot()
        self.assertEqual(snap["slots"]["2"]["status"], "active")
        self.assertEqual(len(snap["history"]), 1)
        self.assertEqual(snap["history"][0]["loss"], 2)
        self.assertFalse(self.send(1, "end", duration=9.8, loss=2, ber=0.3))
    def test_out_of_order_end_cannot_close_new_call(self):
        self.send(1, "start")
        self.now += 10
        self.send(1, "start", src_id=1000002)
        self.assertFalse(self.send(1, "end", at=self.now - 5))
        self.assertEqual(self.state.snapshot()["slots"]["1"]["dmr_id"], 1000002)
    def test_history_survives_restart_but_active_does_not(self):
        self.send(1, "start")
        self.now += 5
        self.send(1, "end")
        self.send(2, "start")
        file = Path(self.tmp.name) / "test.sqlite"
        self.state.close()
        self.state = State(file)
        self.assertEqual(len(self.state.snapshot()["history"]), 1)
        self.assertIsNone(self.state.snapshot()["slots"]["2"])
    def test_disconnect_interrupts_call_and_invalidates_network(self):
        self.state.broker_connection(True)
        self.state.services["gateway"] = "active"
        self.state.ingest("dmr-gateway/json", '{"link":{"network":"BM","action":"linking"}}')
        self.send(1, "start")
        self.now += 3
        self.state.broker_connection(False)
        snap = self.state.snapshot()
        self.assertEqual(snap["slots"]["1"]["status"], "interrupted")
        self.assertEqual(snap["networks"]["BM"]["state"], "unknown")
    def test_unknown_metrics_stay_unknown_and_only_20_visible(self):
        for i in range(25):
            self.now += 1
            self.send(1, "start")
            self.now += 1
            self.send(1, "end")
        snap = self.state.snapshot()
        self.assertEqual(len(snap["history"]), 20)
        self.assertIsNone(snap["history"][0]["ber"])
    def test_bad_input_and_old_metrics(self):
        self.assertFalse(self.state.ingest("dmr-host/json", "[]"))
        self.assertFalse(self.send(True, "start"))
        self.send(1, "start")
        old = datetime.fromtimestamp(self.now - 5, timezone.utc).isoformat()
        self.assertFalse(self.state.ingest("dmr-host/json", json.dumps({"BER":{"mode":"DMR","slot":1,"timestamp":old,"value":50}})))
        self.assertIsNone(self.state.snapshot()["slots"]["1"]["ber"])

if __name__ == "__main__":
    unittest.main()
