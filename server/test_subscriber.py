"""Tests for message validation and handling in subscriber.py. Run from the repo root:

    python -m unittest discover -s server -v
"""

import json
import unittest
from types import SimpleNamespace

from db import EventDatabase
from subscriber import (
    DETECTIONS_TOPIC,
    STATUS_TOPIC,
    DetectionSubscriber,
    InvalidMessage,
    parse_detection,
    parse_status,
)

GOOD_DETECTION = {
    "object": "person",
    "confidence": 0.91,
    "event": "appeared",
    "timestamp": "2026-12-15T09:32:00.123",
    "device": "jetson-1",
}
GOOD_STATUS = {
    "counts": {"person": 2, "cell phone": 0, "backpack": 1},
    "timestamp": "2026-12-15T09:32:01.004",
    "device": "jetson-1",
}


def payload(data) -> bytes:
    return json.dumps(data).encode()


class ParseDetectionTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(parse_detection(payload(GOOD_DETECTION)), GOOD_DETECTION)

    def test_rejects_bad_messages(self):
        bad_cases = {
            "not json": b"hello",
            "json list": b"[1, 2]",
            "missing object": payload({k: v for k, v in GOOD_DETECTION.items() if k != "object"}),
            "unknown event": payload({**GOOD_DETECTION, "event": "exploded"}),
            "confidence as text": payload({**GOOD_DETECTION, "confidence": "high"}),
            "confidence too big": payload({**GOOD_DETECTION, "confidence": 1.5}),
            "confidence as bool": payload({**GOOD_DETECTION, "confidence": True}),
            "empty device": payload({**GOOD_DETECTION, "device": ""}),
        }
        for name, bad in bad_cases.items():
            with self.subTest(name), self.assertRaises(InvalidMessage):
                parse_detection(bad)


class ParseStatusTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(parse_status(payload(GOOD_STATUS)), GOOD_STATUS)

    def test_rejects_bad_counts(self):
        for counts in ["many", {"person": -1}, {"person": 1.5}, {"person": "2"}]:
            with self.subTest(counts=counts), self.assertRaises(InvalidMessage):
                parse_status(payload({**GOOD_STATUS, "counts": counts}))


class OnMessageTest(unittest.TestCase):
    """Feeds fake MQTT messages straight into on_message, no broker needed."""

    def setUp(self):
        self.db = EventDatabase(":memory:")
        self.sub = DetectionSubscriber(self.db, host="unused")

    def tearDown(self):
        self.db.close()

    def deliver(self, topic, body: bytes):
        self.sub.on_message(None, None, SimpleNamespace(topic=topic, payload=body))

    def test_detection_is_saved(self):
        self.deliver(DETECTIONS_TOPIC, payload(GOOD_DETECTION))
        events = self.db.recent_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["object"], "person")

    def test_status_is_saved(self):
        self.deliver(STATUS_TOPIC, payload(GOOD_STATUS))
        self.assertEqual(self.db.latest_status()["counts"], GOOD_STATUS["counts"])

    def test_bad_message_is_ignored_not_crashing(self):
        with self.assertLogs("subscriber", level="WARNING"):
            self.deliver(DETECTIONS_TOPIC, b"garbage")
        self.assertEqual(self.db.recent_events(), [])
        # and it still works afterwards
        self.deliver(DETECTIONS_TOPIC, payload(GOOD_DETECTION))
        self.assertEqual(len(self.db.recent_events()), 1)


if __name__ == "__main__":
    unittest.main()
