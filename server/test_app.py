"""Tests for the Flask app. Run from the repo root:

    python -m unittest discover -s server -v
"""

import tempfile
import unittest
from pathlib import Path

from app import create_app
from db import EventDatabase


class AppTest(unittest.TestCase):
    def setUp(self):
        # A real file, because the app opens a new connection for every request.
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.db")
        self.client = create_app(self.db_path).test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def seed(self):
        db = EventDatabase(self.db_path)
        db.add_event("person", "appeared", 0.9, "2026-12-15T13:05:00.000", "jetson-1")
        db.add_event("person", "disappeared", 0.8, "2026-12-15T13:10:00.000", "jetson-1")
        db.add_event("backpack", "appeared", 0.7, "2026-12-15T14:00:00.000", "jetson-1")
        db.save_status("jetson-1", {"person": 0, "backpack": 1}, "2026-12-15T14:00:01.000")
        db.close()

    def test_hello_page(self):
        self.seed()
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Hello World", html)
        self.assertIn("<strong>3</strong>", html)  # event count

    def test_events_newest_first_and_limit(self):
        self.seed()
        events = self.client.get("/api/events").get_json()
        self.assertEqual([e["object"] for e in events], ["backpack", "person", "person"])
        self.assertEqual(len(self.client.get("/api/events?limit=1").get_json()), 1)

    def test_status(self):
        self.assertEqual(
            self.client.get("/api/status").get_json(),
            {"status": None, "alarm_enabled": False},
        )
        self.seed()
        data = self.client.get("/api/status").get_json()
        self.assertEqual(data["status"]["counts"], {"person": 0, "backpack": 1})

    def test_stats(self):
        self.seed()
        stats = self.client.get("/api/stats").get_json()
        self.assertEqual(stats["total_events"], 3)
        self.assertEqual(stats["counts_per_object"], {"person": 1, "backpack": 1})
        self.assertEqual(len(stats["appearances_per_hour"]), 2)

    def test_health(self):
        self.assertEqual(self.client.get("/health").get_json(), {"ok": True})


if __name__ == "__main__":
    unittest.main()
