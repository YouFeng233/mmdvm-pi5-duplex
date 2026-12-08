"""Persistent state adapted to pinned g4klx MQTT JSON messages."""
import copy
import hashlib
import json
import math
import sqlite3
import threading
import time
from datetime import datetime, timezone

def event_time(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("invalid timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()

def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None

class State:
    def __init__(self, database, identities=None, clock=time.time, demo=False):
        self.clock = clock
        self.demo = demo
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(database), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, started REAL NOT NULL, data TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS seen (digest TEXT PRIMARY KEY, received REAL NOT NULL)")
        self.db.commit()
        self.identities = identities or {}
        self.slots = {1: None, 2: None}
        self.last_by_slot = {1: None, 2: None}
        self.last_event_time = {1: float("-inf"), 2: float("-inf")}
        self.broker = False
        self.modem = {}
        self.networks = {}
        self.services = {"host": "unknown", "gateway": "unknown"}
        self.system = {}
        self.last_received = None
        self.logs = []
        for (raw,) in self.db.execute("SELECT data FROM calls ORDER BY started DESC, id DESC LIMIT 20"):
            call = json.loads(raw)
            self.last_by_slot.setdefault(call["slot"], None)
            if self.last_by_slot[call["slot"]] is None:
                self.last_by_slot[call["slot"]] = call

    def close(self):
        self.db.close()

    def _finish(self, slot, status, at, payload=None):
        call = self.slots[slot]
        if call is None:
            return
        payload = payload or {}
        call.update(ended=at, status=status)
        duration = number(payload.get("duration"))
        call["duration"] = max(0, duration if duration is not None else at - call["started"])
        for name in ("ber", "loss"):
            value = number(payload.get(name))
            if value is not None and 0 <= value <= 100:
                call[name] = value
        if isinstance(payload.get("rssi"), dict):
            call["rssi"] = number(payload["rssi"].get("ave"))
        self.db.execute("INSERT INTO calls (started,data) VALUES (?,?)", (call["started"], json.dumps(call)))
        self.db.execute("DELETE FROM calls WHERE id NOT IN (SELECT id FROM calls ORDER BY started DESC,id DESC LIMIT 1000)")
        self.last_by_slot[slot] = copy.deepcopy(call)
        self.slots[slot] = None

    def broker_connection(self, connected):
        with self.lock:
            self.broker = bool(connected)
            if not connected:
                for slot in (1, 2):
                    self._finish(slot, "interrupted", self.clock())
                self.networks = {key: {**value, "state": "unknown"} for key, value in self.networks.items()}
                self.db.commit()

    def ingest(self, topic, payload):
        if topic not in ("dmr-host/json", "dmr-gateway/json", "dmr-host/log", "dmr-gateway/log"):
            return False
        if not isinstance(payload, str) or len(payload) > 65536:
            return False
        if topic.endswith("/log"):
            # Keep diagnostics local and bounded; never expose raw logs through public state.
            with self.lock:
                self.logs.append(payload[:1000])
                self.logs = self.logs[-100:]
            return True
        try:
            message = json.loads(payload)
            if not isinstance(message, dict):
                return False
        except (ValueError, TypeError):
            return False
        with self.lock:
            self.last_received = self.clock()
            if topic == "dmr-gateway/json":
                link = message.get("link")
                if isinstance(link, dict) and isinstance(link.get("network"), str):
                    action = link.get("action")
                    self.networks[link["network"][:100]] = {
                        "state": {"linking": "connected", "unlinked": "disconnected", "failed": "failed"}.get(action, "unknown"),
                        "reason": str(link.get("reason", ""))[:100],
                        "received": self.clock(),
                    }
                    return True
                return False
            modem = message.get("Modem")
            if isinstance(modem, dict):
                self.modem.update({k: modem[k] for k in ("open", "protocol", "description", "connection", "port", "speed", "problem", "unknown_protocol") if k in modem})
                if modem.get("open") is True:
                    self.modem.pop("problem", None)
                    self.modem.pop("unknown_protocol", None)
                self.modem["received"] = self.clock()
                return True
            for kind, field in (("BER", "ber"), ("RSSI", "rssi"), ("Text", "alias")):
                item = message.get(kind)
                if isinstance(item, dict) and item.get("mode") == "DMR":
                    slot = item.get("slot")
                    if slot not in (1, 2) or self.slots[slot] is None:
                        return False
                    try:
                        if event_time(item.get("timestamp")) < self.slots[slot]["started"]:
                            return False
                    except (ValueError, TypeError, OverflowError):
                        return False
                    value = str(item.get("value", ""))[:100] if kind == "Text" else number(item.get("value"))
                    if value is not None:
                        self.slots[slot][field] = value
                    return True
            data = message.get("DMR")
            if not isinstance(data, dict) or data.get("slot") not in (1, 2):
                return False
            slot = data["slot"]
            if isinstance(slot, bool):
                return False
            try:
                at = event_time(data.get("timestamp"))
            except (ValueError, TypeError, OverflowError):
                return False
            if at < self.last_event_time[slot]:
                return False
            action = data.get("action")
            if action not in ("start", "late_entry", "end", "lost", "timeout"):
                return False
            digest = hashlib.sha256((topic + json.dumps(message, sort_keys=True)).encode()).hexdigest()
            if self.db.execute("SELECT 1 FROM seen WHERE digest=?", (digest,)).fetchone():
                return False
            if action in ("start", "late_entry"):
                src, dst = data.get("src_id"), data.get("dst_id")
                if not isinstance(src, int) or isinstance(src, bool) or not 1 <= src <= 16777215:
                    return False
                if not isinstance(dst, int) or isinstance(dst, bool) or not 1 <= dst <= 16777215:
                    return False
                source = data.get("source")
                if source not in ("rf", "network"):
                    return False
                existing = self.slots[slot]
                if action == "late_entry" and existing and (existing["dmr_id"], existing["target"]) == (src, dst):
                    return False
                self._finish(slot, "interrupted", at)
                identity = self.identities.get(str(src), {})
                self.slots[slot] = {
                    "slot": slot, "started": at, "ended": None, "status": "active",
                    "dmr_id": src, "callsign": str(identity.get("callsign") or data.get("src_info") or src)[:100],
                    "name": str(identity.get("name", ""))[:100], "country": str(identity.get("country", ""))[:100],
                    "city": str(identity.get("city", ""))[:100], "source": source,
                    "target": dst, "group": data.get("group") == "yes",
                    "duration": 0, "ber": None, "loss": None, "rssi": None,
                }
            else:
                self._finish(slot, action, at, data)
            self.last_event_time[slot] = at
            self.db.execute("INSERT INTO seen VALUES (?,?)", (digest, self.clock()))
            self.db.execute("DELETE FROM seen WHERE digest NOT IN (SELECT digest FROM seen ORDER BY received DESC LIMIT 5000)")
            self.db.commit()
            return True

    def snapshot(self):
        with self.lock:
            now = self.clock()
            # MQTT can stay connected after Host exits or the modem resets.
            # Preserve history, but do not present a known broken radio as live.
            radio_unavailable = (
                self.services.get("host") in ("inactive", "failed", "deactivating")
                or self.modem.get("open") is False
            )
            for slot in (1, 2):
                if radio_unavailable:
                    self._finish(slot, "interrupted", now)
                call = self.slots[slot]
                if call and now - call["started"] > 300:
                    self._finish(slot, "stale", now)
            self.db.commit()
            slots = {}
            for slot in (1, 2):
                call = copy.deepcopy(self.slots[slot] or self.last_by_slot[slot])
                if call and call["status"] == "active":
                    call["duration"] = max(0, now - call["started"])
                slots[str(slot)] = call
            history = [json.loads(row[0]) for row in self.db.execute("SELECT data FROM calls ORDER BY started DESC,id DESC LIMIT 20")]
            networks = copy.deepcopy(self.networks)
            if not self.broker or self.services.get("gateway") != "active":
                for network in networks.values():
                    network["state"] = "unknown"
            return {"now": now, "demo": self.demo, "broker": self.broker, "slots": slots,
                    "history": history, "networks": networks, "modem": copy.deepcopy(self.modem),
                    "services": copy.deepcopy(self.services), "system": copy.deepcopy(self.system),
                    "last_received": self.last_received}
