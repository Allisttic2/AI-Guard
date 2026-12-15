"""MQTT subscriber: listens for Jetson messages and stores them in SQLite.

Follows shared/message_schema.md:
    t4/detections -> every event is saved to the events table
    t4/status     -> only the newest status per device is kept

Usage:
    python server/subscriber.py                        # on the server (broker on localhost)
    python server/subscriber.py --host 100.111.64.81   # from a laptop, over Tailscale
"""

from __future__ import annotations

import argparse
import json
import logging
from numbers import Real

import paho.mqtt.client as mqtt

from db import DEFAULT_DB_PATH, VALID_EVENTS, EventDatabase

DETECTIONS_TOPIC = "t4/detections"
STATUS_TOPIC = "t4/status"

log = logging.getLogger("subscriber")


class InvalidMessage(ValueError):
    """A message that does not follow shared/message_schema.md."""


# ------------------------------------------------------------- validation

def _load_json(payload: bytes) -> dict:
    try:
        data = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidMessage(f"not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise InvalidMessage("JSON must be an object")
    return data


def _require_strings(data: dict, fields: list[str]) -> None:
    for field in fields:
        value = data.get(field)
        if not isinstance(value, str) or not value:
            raise InvalidMessage(f"field '{field}' must be a non-empty string")


def parse_detection(payload: bytes) -> dict:
    """Check a t4/detections message. Returns it as a dict or raises InvalidMessage."""
    data = _load_json(payload)
    _require_strings(data, ["object", "event", "timestamp", "device"])
    if data["event"] not in VALID_EVENTS:
        raise InvalidMessage(f"field 'event' must be one of {VALID_EVENTS}")
    confidence = data.get("confidence")
    # bool is a subclass of int in Python, so rule it out explicitly.
    if isinstance(confidence, bool) or not isinstance(confidence, Real):
        raise InvalidMessage("field 'confidence' must be a number")
    if not 0.0 <= confidence <= 1.0:
        raise InvalidMessage("field 'confidence' must be between 0 and 1")
    return data


def parse_status(payload: bytes) -> dict:
    """Check a t4/status message. Returns it as a dict or raises InvalidMessage."""
    data = _load_json(payload)
    _require_strings(data, ["timestamp", "device"])
    counts = data.get("counts")
    if not isinstance(counts, dict):
        raise InvalidMessage("field 'counts' must be an object")
    for name, count in counts.items():
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise InvalidMessage(f"count for '{name}' must be a whole number >= 0")
    return data


# ------------------------------------------------------------- subscriber

class DetectionSubscriber:
    """Connects to the MQTT broker and hands valid messages to the database."""

    def __init__(self, db: EventDatabase, host: str, port: int = 1883):
        self.db = db
        self.host = host
        self.port = port
        try:  # paho-mqtt 2.x
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        except AttributeError:  # paho-mqtt 1.x
            self.client = mqtt.Client()
        # Callbacks: paho calls these for us when something happens.
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_message = self.on_message

    def on_connect(self, client, userdata, flags, reason_code, properties=None):
        failed = getattr(reason_code, "is_failure", reason_code != 0)
        if failed:
            log.error("Broker refused connection: %s", reason_code)
            return
        log.info("Connected to %s:%s", self.host, self.port)
        # Subscribe here (not once at start) so we re-subscribe after a reconnect.
        client.subscribe([(DETECTIONS_TOPIC, 0), (STATUS_TOPIC, 0)])

    def on_disconnect(self, client, userdata, *args):
        log.warning("Disconnected from broker, paho will try to reconnect")

    def on_message(self, client, userdata, msg):
        try:
            if msg.topic == DETECTIONS_TOPIC:
                data = parse_detection(msg.payload)
                row_id = self.db.add_event(
                    data["object"], data["event"], data["confidence"],
                    data["timestamp"], data["device"],
                )
                log.info("Saved event #%d: %s %s (%s)",
                         row_id, data["object"], data["event"], data["device"])
            elif msg.topic == STATUS_TOPIC:
                data = parse_status(msg.payload)
                self.db.save_status(data["device"], data["counts"], data["timestamp"])
                log.debug("Status from %s: %s", data["device"], data["counts"])
        except InvalidMessage as exc:
            log.warning("Ignored bad message on %s: %s", msg.topic, exc)
        except Exception:
            # Never let one message crash the subscriber.
            log.exception("Unexpected error handling message on %s", msg.topic)

    def run(self) -> None:
        log.info("Connecting to MQTT broker at %s:%s ...", self.host, self.port)
        self.client.connect(self.host, self.port)
        self.client.loop_forever()  # blocks; handles reconnects by itself


def main() -> None:
    parser = argparse.ArgumentParser(description="Store AI-Guard MQTT messages in SQLite.")
    parser.add_argument("--host", default="localhost", help="MQTT broker address")
    parser.add_argument("--port", type=int, default=1883, help="MQTT broker port")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite database file")
    parser.add_argument("--verbose", action="store_true", help="also log every status message")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
    )

    db = EventDatabase(args.db)
    log.info("Using database %s", args.db)
    try:
        DetectionSubscriber(db, args.host, args.port).run()
    except KeyboardInterrupt:
        log.info("Stopped")
    finally:
        db.close()


if __name__ == "__main__":
    main()
