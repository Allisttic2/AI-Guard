"""Unit tests for jetson/tracker.py. No camera, broker or model needed.

Run from the repo root:  python -m unittest discover -s jetson -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tracker import EventTracker, iou  # noqa: E402

CLASSES = ["person", "cell phone", "backpack"]
BOX = (0, 0, 100, 100)
MOVED = (10, 10, 110, 110)  # overlaps BOX strongly
OTHER = (300, 300, 400, 400)  # far away


class _Det:
    """Minimal stand-in for detector.Detection."""

    def __init__(self, class_name: str, confidence: float, bbox):
        self.class_name = class_name
        self.confidence = confidence
        self.bbox = bbox


class IouTests(unittest.TestCase):
    def test_identical_boxes(self):
        self.assertAlmostEqual(iou(BOX, BOX), 1.0)

    def test_disjoint_boxes(self):
        self.assertAlmostEqual(iou(BOX, OTHER), 0.0)

    def test_partial_overlap(self):
        # 50x100 overlap of two 100x100 boxes -> 5000 / 15000
        self.assertAlmostEqual(iou((0, 0, 100, 100), (50, 0, 150, 100)), 1 / 3)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        # grace_frames=2: a track survives 2 missing frames, expires on the 3rd.
        self.trk = EventTracker(CLASSES, grace_frames=2)

    def test_appeared_then_disappeared_after_grace(self):
        events = self.trk.update([_Det("person", 0.9, BOX)])
        self.assertEqual([(e.object, e.event) for e in events], [("person", "appeared")])
        self.assertEqual(self.trk.counts(), {"person": 1, "cell phone": 0, "backpack": 0})

        # Still visible (slightly moved): no new events.
        self.assertEqual(self.trk.update([_Det("person", 0.95, MOVED)]), [])

        # Missing: grace period first (no events), then disappeared.
        self.assertEqual(self.trk.update([]), [])
        self.assertEqual(self.trk.update([]), [])
        events = self.trk.update([])
        self.assertEqual(
            [(e.object, e.event, e.confidence) for e in events],
            [("person", "disappeared", 0.95)],
        )
        self.assertEqual(self.trk.counts()["person"], 0)

    def test_no_duplicate_appear_while_visible(self):
        self.trk.update([_Det("person", 0.8, BOX)])
        self.assertEqual(self.trk.update([_Det("person", 0.9, BOX)]), [])

    def test_two_people_side_by_side(self):
        events = self.trk.update([_Det("person", 0.8, BOX), _Det("person", 0.7, OTHER)])
        self.assertEqual(sorted(e.event for e in events), ["appeared", "appeared"])
        self.assertEqual(self.trk.counts()["person"], 2)

    def test_confidence_is_highest_seen(self):
        self.trk.update([_Det("person", 0.6, BOX)])
        self.trk.update([_Det("person", 0.99, MOVED)])
        self.trk.update([_Det("person", 0.5, BOX)])
        self.trk.update([])
        self.trk.update([])
        events = self.trk.update([])
        self.assertEqual(len(events), 1)
        self.assertEqual(
            (events[0].object, events[0].event, events[0].confidence),
            ("person", "disappeared", 0.99),
        )

    def test_counts_always_include_every_class(self):
        self.assertEqual(
            self.trk.counts(), {"person": 0, "cell phone": 0, "backpack": 0}
        )

    def test_class_change_starts_a_new_track(self):
        self.trk.update([_Det("person", 0.9, BOX)])
        # Same box, but now detected as a backpack: new track appears right away,
        # the old person track expires after the grace period.
        events = self.trk.update([_Det("backpack", 0.9, BOX)])
        self.assertEqual([(e.object, e.event) for e in events], [("backpack", "appeared")])
        self.assertEqual(self.trk.update([]), [])
        events = self.trk.update([])
        self.assertEqual([(e.object, e.event) for e in events], [("person", "disappeared")])


if __name__ == "__main__":
    unittest.main()