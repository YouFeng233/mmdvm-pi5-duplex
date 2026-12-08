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
    def test_radio_failure_ends_both_slots_without_broker_disconnect(self):
        for failure in ('inactive', 'failed', 'deactivating', 'modem'):
            with self.subTest(failure=failure):
                self.state.broker_connection(True)
                self.state.services['host'] = 'active'
                self.state.modem = {'open': True}
                self.now += 10
                self.send(1, 'start')
                self.send(2, 'start', src_id=1000002)
                self.now += 2
                if failure == 'modem':
                    self.state.modem = {'open': False}
                else:
                    self.state.services['host'] = failure
                snap = self.state.snapshot()
                self.assertTrue(snap['broker'])
                for slot in ('1', '2'):
                    self.assertEqual(snap['slots'][slot]['status'], 'interrupted')
                    self.assertEqual(snap['slots'][slot]['duration'], 2)
                count = len(snap['history'])
                self.assertEqual(len(self.state.snapshot()['history']), count)
                self.state.services['host'] = 'active'
                self.state.modem = {'open': True}
                self.assertEqual(self.state.snapshot()['slots']['1']['status'], 'interrupted')
                self.now += 1
                self.send(1, 'start')
                self.assertEqual(self.state.snapshot()['slots']['1']['status'], 'active')
                self.assertEqual(self.state.snapshot()['slots']['2']['status'], 'interrupted')

    def test_unknown_diagnostics_do_not_interrupt_received_caller_events(self):
        self.state.broker_connection(True)
        self.state.services['host']='active'
        self.send(1,'start');self.send(2,'start',src_id=1000002)
        for reason in ('connection_evidence_unavailable','diagnostics_unavailable'):
            self.state.modem={'open':None,'problem':reason}
            snapshot=self.state.snapshot()
            self.assertTrue(all(snapshot['slots'][str(slot)]['status']=='active' for slot in (1,2)))
            self.assertEqual(snapshot['history'],[])
        self.state.modem={'open':False,'problem':'no_reply'}
        self.assertTrue(all(self.state.snapshot()['slots'][str(slot)]['status']=='interrupted' for slot in (1,2)))

    def test_oled_uses_last_labels_after_radio_failure(self):
        from unittest.mock import patch
        from PIL import ImageDraw
        from dmr_dashboard.oled import frame
        from dmr_dashboard.settings import validate, oled_config
        self.state.broker_connection(True)
        self.state.services['host'] = 'active'
        self.state.modem = {'open': True}
        self.send(1, 'start')
        self.send(2, 'start', src_id=1000002)
        self.state.modem = {'open': False}
        snapshot = self.state.snapshot()
        original = ImageDraw.ImageDraw.text
        for model, size in (('sh1106_128x64', (128,64)), ('sh1107_128x128', (128,128))):
            labels = []
            def draw_text(draw, xy, text, *args, **kwargs):
                labels.append(text)
                return original(draw, xy, text, *args, **kwargs)
            config = oled_config(validate({'callsign':'TEST1', 'dmr_id':1000001,
                'rx_frequency':434755000, 'tx_frequency':439755000, 'oled_model':model}))
            with patch.object(ImageDraw.ImageDraw, 'text', draw_text):
                image = frame(snapshot, config, size)
            self.assertIsNotNone(image.getbbox())
            self.assertEqual(sum(' LAST' in label for label in labels), 2)
            self.assertFalse(any(' LIVE' in label for label in labels))

    def test_unknown_radio_health_does_not_invent_a_call_termination(self):
        self.state.broker_connection(True)
        self.send(1, 'start')
        self.assertEqual(self.state.snapshot()['slots']['1']['status'], 'active')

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
