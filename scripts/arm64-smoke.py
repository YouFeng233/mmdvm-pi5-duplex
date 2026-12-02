#!/usr/bin/env python3
"""Exercise actual ARM64 executables plus the real MQTT collector, without RF."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project / "dashboard"))
from dmr_dashboard.state import State
from dmr_dashboard.mqtt import start

def wait_for(check, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.1)
    raise RuntimeError("timed out waiting for integration condition")

results = Path(os.environ.get("DMR_TEST_RESULTS", "/results"))
results.mkdir(parents=True, exist_ok=True)
processes, handles = [], []
report = {"architecture": os.uname().machine, "checks": {}, "no_external_master": True}
try:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        broker_cfg = root / "mosquitto.conf"
        broker_cfg.write_text("listener 1883 127.0.0.1\nallow_anonymous true\n")
        def launch(command, name):
            out = (results / (name + ".log")).open("w")
            handles.append(out)
            proc = subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT)
            processes.append(proc)
            return proc
        broker = launch(["mosquitto", "-c", str(broker_cfg)], "broker")
        state = State(root / "calls.sqlite")
        mqtt = start(state)
        wait_for(lambda: state.broker)
        report["checks"]["mqtt_connection"] = True
        host_text = (project / "config/Host.ini.example").read_text()
        host_text = host_text.replace("Protocol=uart", "Protocol=null").replace("Callsign=CHANGE_ME", "Callsign=TEST")
        host_text = host_text.replace("Id=0", "Id=1000001").replace("[DMR Network]\nEnable=0", "[DMR Network]\nEnable=1")
        gateway_text = (project / "config/Gateway.ini.example").read_text().replace("Id=0", "Id=1000001")
        (root / "Host.ini").write_text(host_text)
        (root / "Gateway.ini").write_text(gateway_text)
        gateway = launch(["/artifacts/dmr/DMRGateway", str(root / "Gateway.ini")], "gateway")
        host = launch(["/artifacts/dmr/MMDVM-Host", str(root / "Host.ini")], "host")
        wait_for(lambda: "DMR RF Parameters" in (results / "host.log").read_text(), timeout=20)
        assert gateway.poll() is None and host.poll() is None
        report["checks"]["host_and_gateway_running"] = True
        def publish(payload):
            subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-t", "dmr-host/json", "-q", "2", "-m", json.dumps(payload)], check=True)
        from datetime import datetime, timezone
        def stamp():
            return datetime.now(timezone.utc).isoformat()
        for slot in (1, 2):
            publish({"DMR": {"timestamp": stamp(), "action": "start", "slot": slot,
                "source": "network", "src_id": 1000000 + slot, "src_info": "TEST" + str(slot),
                "dst_id": 91 if slot == 1 else 46001, "group": "yes"}})
        wait_for(lambda: all(state.snapshot()["slots"][str(s)] for s in (1, 2)))
        report["checks"]["two_slots_over_real_mqtt"] = True
        for slot in (1, 2):
            publish({"DMR": {"timestamp": stamp(), "action": "end", "slot": slot,
                "duration": 2.5, "ber": 0.1, "loss": 0}})
        wait_for(lambda: len(state.snapshot()["history"]) == 2)
        report["checks"]["history_over_real_mqtt"] = True
        host.send_signal(signal.SIGTERM)
        gateway.send_signal(signal.SIGTERM)
        host.wait(timeout=10)
        gateway.wait(timeout=10)
        assert host.returncode == 0 and gateway.returncode == 0
        report["checks"]["clean_sigterm"] = True
        mqtt.disconnect()
        mqtt.loop_stop()
        state.close()
        report["passed"] = True
finally:
    for proc in reversed(processes):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    for handle in handles:
        handle.close()
    (results / "arm64-smoke.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
