"""Tests for db.py. Run from the repo root:

    python -m unittest discover -s server -v
"""

import unittest

from db import EventDatabase


class EventDatabaseTest(unittest.TestCase):
    def setUp(self):
        # ":memory:" = a throwaway database that only lives in RAM during the test.
        self.db = EventDatabase(":memory:")

    def tearDown(self):
        self.db.close()

    def add(self, obj="person", event="appeared", ts="2026-12-15T13:00:00.000"):
        return self.db.add_event(obj, event, 0.9, ts, "jetson-1")

    def test_add_and_read_back(self):
        self.add("person")
        self.add("backpack")
        events = self.db.recent_events()
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["object"], "backpack")  # newest first
        self.assertEqual(events[1]["device"], "jetson-1")
        self.assertTrue(events[0]["received_at"])

    def test_recent_events_limit(self):
        for _ in range(10):
            self.add()
        self.assertEqual(len(self.db.recent_events(limit=3)), 3)

    def test_counts_only_appearances(self):
        self.add("person")
        self.add("person")
        self.add("person", event="disappeared")
        self.add("cell phone")
        self.assertEqual(self.db.counts_per_object(), {"person": 2, "cell phone": 1})

    def test_appearances_per_hour(self):
        self.add("person", ts="2026-12-15T13:05:00.000")
        self.add("person", ts="2026-12-15T13:55:00.000")
        self.add("person", ts="2026-12-15T14:01:00.000")
        self.assertEqual(self.db.appearances_per_hour(), [
            {"hour": "2026-12-15T13", "object": "person", "count": 2},
            {"hour": "2026-12-15T14", "object": "person", "count": 1},
        ])

    def test_clear_events(self):
        self.add()
        self.add()
        self.assertEqual(self.db.clear_events(), 2)
        self.assertEqual(self.db.recent_events(), [])

    def test_invalid_event_rejected(self):
        with self.assertRaises(Exception):
            self.add(event="exploded")

    def test_status_keeps_only_newest(self):
        self.assertIsNone(self.db.latest_status())
        self.db.save_status("jetson-1", {"person": 1}, "t1", received_at="2026-12-15T13:00:00")
        self.db.save_status("jetson-1", {"person": 3}, "t2", received_at="2026-12-15T13:00:01")
        status = self.db.latest_status()
        self.assertEqual(status["counts"], {"person": 3})
        self.assertEqual(
            self.db.conn.execute("SELECT COUNT(*) FROM latest_status").fetchone()[0], 1
        )

    def test_alarm_setting(self):
        self.assertFalse(self.db.alarm_enabled())  # off by default
        self.db.set_alarm_enabled(True)
        self.assertTrue(self.db.alarm_enabled())
        self.db.set_alarm_enabled(False)
        self.assertFalse(self.db.alarm_enabled())


if __name__ == "__main__":
    unittest.main()
