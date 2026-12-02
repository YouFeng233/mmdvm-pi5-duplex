"""Only subscribe to local upstream telemetry; never publish control commands."""
import json
import logging

def start(state, host="127.0.0.1", port=1883):
    import paho.mqtt.client as mqtt
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="dmr-desktop-observer")
    def connected(client, userdata, flags, reason_code, properties):
        ok = reason_code == 0
        state.broker_connection(ok)
        if ok:
            client.subscribe([("dmr-host/json", 2), ("dmr-gateway/json", 2),
                              ("dmr-host/log", 1), ("dmr-gateway/log", 1)])
    def disconnected(client, userdata, flags, reason_code, properties):
        state.broker_connection(False)
    def received(client, userdata, message):
        try:
            state.ingest(message.topic, message.payload.decode("utf-8"))
        except (UnicodeError, ValueError, TypeError):
            logging.warning("Rejected malformed telemetry")
        except Exception:
            logging.exception("Telemetry handling failed")
    client.on_connect = connected
    client.on_disconnect = disconnected
    client.on_message = received
    client.reconnect_delay_set(1, 30)
    client.connect_async(host, port, 60)
    client.loop_start()
    return client
