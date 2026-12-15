"""SQLite storage for AI-Guard.

This is the only module that talks SQL. The subscriber writes through it and
the Flask app (later) reads through it, so if the database ever changes, only
this file needs to change.

Tables:
    events         one row per detection event (the history)
    latest_status  the newest status per device (the live counter)
    settings       small key/value settings, e.g. whether the alarm is on
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "ai_guard.db"
VALID_EVENTS = ("appeared", "disappeared")

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    object      TEXT NOT NULL,
    event       TEXT NOT NULL CHECK (event IN ('appeared', 'disappeared')),
    confidence  REAL NOT NULL,
    timestamp   TEXT NOT NULL,   -- when the Jetson saw it (Jetson clock)
    received_at TEXT NOT NULL,   -- when the server got it (server clock)
    device      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events (timestamp);

CREATE TABLE IF NOT EXISTS latest_status (
    device      TEXT PRIMARY KEY,
    counts      TEXT NOT NULL,   -- JSON, e.g. {"person": 2, "backpack": 0}
    timestamp   TEXT NOT NULL,
    received_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


class EventDatabase:
    """Small wrapper around one SQLite connection."""

    def __init__(self, path: str | Path = DEFAULT_DB_PATH):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row  # rows behave like dicts
        if self.path != ":memory:":
            # WAL lets the dashboard read while the subscriber writes.
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # ---------------------------------------------------------------- events

    def add_event(
        self,
        obj: str,
        event: str,
        confidence: float,
        timestamp: str,
        device: str,
        received_at: str | None = None,
    ) -> int:
        """Store one detection event. Returns the new row id."""
        # "with self.conn" = one transaction: commit on success, roll back on error.
        # The ? placeholders let SQLite insert the values safely (no SQL injection).
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO events (object, event, confidence, timestamp, received_at, device)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (obj, event, float(confidence), timestamp, received_at or now_iso(), device),
            )
        return cursor.lastrowid

    def recent_events(self, limit: int = 50) -> list[dict]:
        """Newest events first, for the live log."""
        rows = self.conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    def event_count(self) -> int:
        """Total number of stored events."""
        return self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def counts_per_object(self) -> dict[str, int]:
        """How many times each object has appeared in total, for graphs."""
        rows = self.conn.execute(
            "SELECT object, COUNT(*) AS n FROM events"
            " WHERE event = 'appeared' GROUP BY object ORDER BY n DESC"
        ).fetchall()
        return {row["object"]: row["n"] for row in rows}

    def appearances_per_hour(self) -> list[dict]:
        """Appearances grouped by hour and object, for a time graph.

        Example row: {"hour": "2026-12-15T13", "object": "person", "count": 4}
        """
        rows = self.conn.execute(
            "SELECT substr(timestamp, 1, 13) AS hour, object, COUNT(*) AS count"
            " FROM events WHERE event = 'appeared'"
            " GROUP BY hour, object ORDER BY hour"
        ).fetchall()
        return [dict(row) for row in rows]

    def clear_events(self) -> int:
        """Delete the whole event history (admin page). Returns rows deleted."""
        with self.conn:
            cursor = self.conn.execute("DELETE FROM events")
        return cursor.rowcount

    # ---------------------------------------------------------------- status

    def save_status(
        self,
        device: str,
        counts: dict[str, int],
        timestamp: str,
        received_at: str | None = None,
    ) -> None:
        """Keep only the newest status per device (overwrites the old one)."""
        with self.conn:
            self.conn.execute(
                "INSERT INTO latest_status (device, counts, timestamp, received_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT (device) DO UPDATE SET"
                "   counts = excluded.counts,"
                "   timestamp = excluded.timestamp,"
                "   received_at = excluded.received_at",
                (device, json.dumps(counts), timestamp, received_at or now_iso()),
            )

    def latest_status(self) -> dict | None:
        """The most recently received status from any device, or None."""
        row = self.conn.execute(
            "SELECT * FROM latest_status ORDER BY received_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        status = dict(row)
        status["counts"] = json.loads(status["counts"])
        return status

    # -------------------------------------------------------------- settings

    def alarm_enabled(self) -> bool:
        """Whether the alarm is armed. Off until someone turns it on."""
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = 'alarm_enabled'"
        ).fetchone()
        return row is not None and row["value"] == "1"

    def set_alarm_enabled(self, enabled: bool) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO settings (key, value) VALUES ('alarm_enabled', ?)"
                " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                ("1" if enabled else "0",),
            )
