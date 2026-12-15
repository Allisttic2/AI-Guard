"""Fake publisher: sends the same MQTT messages as the Jetson, with made-up data.

Lets the server and dashboard be built and tested without the Jetson.
Follows shared/message_schema.md.

Examples:
    python tools/fake_publisher.py --host 192.168.1.10
    python tools/fake_publisher.py --stdout          # no broker, just print
"""

from __future__ import annotations

import argparse
import json
import random
import time
from datetime import datetime

DETECTIONS_TOPIC = "t4/detections"
STATUS_TOPIC = "t4/status"
DEFAULT_CLASSES = ["person", "cell phone", "backpack"]


def now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


class FakeRoom:
    """Simulates how many of each object are in view, changing at random."""

    def __init__(self, classes: list[str], max_per_class: int = 5):
        self.classes = classes
        self.max_per_class = max_per_class
        self.counts = {name: 0 for name in classes}

    def step(self) -> list[tuple[str, str]]:
        """Advance one tick. Returns a list of (object, event) changes."""
        changes = []
        for name in self.classes:
            roll = random.random()
            if roll < 0.08 and self.counts[name] < self.max_per_class:
                self.counts[name] += 1
                changes.append((name, "appeared"))
            elif roll > 0.94 and self.counts[name] > 0:
                self.counts[name] -= 1
                changes.append((name, "disappeared"))
        return changes


class Sink:
    """Where messages go. Subclasses send them to MQTT or print them."""

    def send(self, topic: str, payload: dict) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class StdoutSink(Sink):
    def send(self, topic: str, payload: dict) -> None:
        print(f"{topic}  {json.dumps(payload)}", flush=True)


class MqttSink(Sink):
    def __init__(self, host: str, port: int):
        import paho.mqtt.client as mqtt

        try:  # paho-mqtt 2.x
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        except AttributeError:  # paho-mqtt 1.x
            self.client = mqtt.Client()
        self.client.connect(host, port)
        self.client.loop_start()
        print(f"Connected to MQTT broker at {host}:{port}", flush=True)

    def send(self, topic: str, payload: dict) -> None:
        self.client.publish(topic, json.dumps(payload))
        print(f"{topic}  {json.dumps(payload)}", flush=True)

    def close(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()


class FakePublisher:
    def __init__(self, sink: Sink, room: FakeRoom, device: str, status_interval: float):
        self.sink = sink
        self.room = room
        self.device = device
        self.status_interval = status_interval

    def publish_event(self, obj: str, event: str) -> None:
        self.sink.send(DETECTIONS_TOPIC, {
            "object": obj,
            "confidence": round(random.uniform(0.55, 0.98), 2),
            "event": event,
            "timestamp": now_iso(),
            "device": self.device,
        })

    def publish_status(self) -> None:
        self.sink.send(STATUS_TOPIC, {
            "counts": dict(self.room.counts),
            "timestamp": now_iso(),
            "device": self.device,
        })

    def run(self, duration: float | None = None) -> None:
        start = time.monotonic()
        while duration is None or time.monotonic() - start < duration:
            for obj, event in self.room.step():
                self.publish_event(obj, event)
            self.publish_status()
            time.sleep(self.status_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="localhost", help="MQTT broker address")
    parser.add_argument("--port", type=int, default=1883, help="MQTT broker port")
    parser.add_argument("--device", default="fake-jetson", help="device name in messages")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between status messages")
    parser.add_argument("--classes", nargs="+", default=DEFAULT_CLASSES, help="object class names")
    parser.add_argument("--duration", type=float, default=None, help="stop after N seconds")
    parser.add_argument("--stdout", action="store_true", help="print messages instead of using MQTT")
    args = parser.parse_args()

    sink = StdoutSink() if args.stdout else MqttSink(args.host, args.port)
    publisher = FakePublisher(sink, FakeRoom(args.classes), args.device, args.interval)
    try:
        publisher.run(args.duration)
    except KeyboardInterrupt:
        pass
    finally:
        sink.close()


if __name__ == "__main__":
    main()
