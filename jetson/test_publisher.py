"""Unit tests for jetson/publisher.py against the message contract.

The payloads are validated with the server's own parser (server/subscriber.py),
so the Jetson side and the server can never drift apart.

Run from the repo root:  python -m unittest discover -s jetson -v
"""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

JETSON_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(JETSON_DIR)
sys.path.insert(0, JETSON_DIR)
# subscriber.py imports its neighbours directly (from db import ...), so the
# server folder must be importable too.
sys.path.insert(0, os.path.join(REPO_ROOT, "server"))

import publisher  # noqa: E402
from subscriber import InvalidMessage, parse_detection, parse_status  # noqa: E402

ISO_MS_RE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}$"


class _CapturingSink(publisher.Sink):
    def __init__(self):
        self.sent = []

    def send(self, topic: str, payload: dict, qos: int = 0) -> None:
        self.sent.append((topic, qos, payload))


class EventPayloadTests(unittest.TestCase):
    def test_event_passes_server_validation(self):
        sink = _CapturingSink()
        pub = publisher.Publisher(sink, "jetson-1")
        pub.publish_event("cell phone", "disappeared", 0.4567)

        topic, qos, payload = sink.sent[0]
        self.assertEqual(topic, publisher.DETECTIONS_TOPIC)
        self.assertEqual(topic, "t4/detections")
        self.assertEqual(qos, 1)

        data = parse_detection(json.dumps(payload).encode())  # server must accept it
        self.assertEqual(data["object"], "cell phone")
        self.assertEqual(data["event"], "disappeared")
        self.assertEqual(data["device"], "jetson-1")
        self.assertAlmostEqual(data["confidence"], 0.4567, places=2)
        self.assertRegex(data["timestamp"], ISO_MS_RE)

    def test_status_passes_server_validation(self):
        sink = _CapturingSink()
        pub = publisher.Publisher(sink, "jetson-1")
        pub.publish_status({"person": 2, "cell phone": 0, "backpack": 1})

        topic, qos, payload = sink.sent[0]
        self.assertEqual(topic, publisher.STATUS_TOPIC)
        self.assertEqual(topic, "t4/status")
        self.assertEqual(qos, 0)

        data = parse_status(json.dumps(payload).encode())
        self.assertEqual(data["counts"], {"person": 2, "cell phone": 0, "backpack": 1})
        self.assertEqual(data["device"], "jetson-1")
        self.assertRegex(data["timestamp"], ISO_MS_RE)

    def test_server_rejects_incomplete_event(self):
        # Sanity check: the validation is real, not a rubber stamp.
        with self.assertRaises(InvalidMessage):
            parse_detection(json.dumps({"object": "person"}).encode())


class StdoutSinkTests(unittest.TestCase):
    def test_prints_topic_and_valid_json(self):
        pub = publisher.Publisher(publisher.StdoutSink(), "test-dev")
        buf = io.StringIO()
        with redirect_stdout(buf):
            pub.publish_event("person", "appeared", 0.5)
        line = buf.getvalue().strip()
        topic, payload = line.split("  ", 1)
        self.assertEqual(topic, publisher.DETECTIONS_TOPIC)
        parse_detection(payload.encode())  # must be valid per the server


if __name__ == "__main__":
    unittest.main()