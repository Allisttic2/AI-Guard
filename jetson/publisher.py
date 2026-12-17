"""MQTT publisher following shared/message_schema.md.

Two topics:
    t4/detections  event messages, sent only when something changes
    t4/status      current counts, sent about once per second

The Sink pattern mirrors tools/fake_publisher.py: messages can be printed
(--dry-run, no broker needed) or sent over MQTT.
"""

from __future__ import annotations

import json
from datetime import datetime

DETECTIONS_TOPIC = "t4/detections"
STATUS_TOPIC = "t4/status"


def now_iso() -> str:
    """Local time, ISO 8601 with milliseconds, no time zone (per the schema)."""
    return datetime.now().isoformat(timespec="milliseconds")


class Sink:
    """Where messages go. Subclasses send them to MQTT or print them."""

    def send(self, topic: str, payload: dict, qos: int = 0) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class StdoutSink(Sink):
    def send(self, topic: str, payload: dict, qos: int = 0) -> None:
        print(f"{topic}  {json.dumps(payload)}", flush=True)


class MqttSink(Sink):
    def __init__(self, host: str, port: int = 1883):
        import paho.mqtt.client as mqtt

        try:  # paho-mqtt 2.x
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        except AttributeError:  # paho-mqtt 1.x
            self.client = mqtt.Client()
        self.client.connect(host, port)
        self.client.loop_start()

    def send(self, topic: str, payload: dict, qos: int = 0) -> None:
        self.client.publish(topic, json.dumps(payload), qos=qos)

    def close(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()


class Publisher:
    """Builds schema-compliant messages and hands them to a sink."""

    def __init__(self, sink: Sink, device: str):
        self.sink = sink
        self.device = device

    def publish_event(self, object: str, event: str, confidence: float) -> None:
        payload = {
            "object": object,
            "confidence": round(float(confidence), 3),
            "event": event,
            "timestamp": now_iso(),
            "device": self.device,
        }
        self.sink.send(DETECTIONS_TOPIC, payload, qos=1)

    def publish_status(self, counts: dict[str, int]) -> None:
        payload = {
            "counts": {name: int(counts[name]) for name in counts},
            "timestamp": now_iso(),
            "device": self.device,
        }
        self.sink.send(STATUS_TOPIC, payload, qos=0)

    def close(self) -> None:
        self.sink.close()