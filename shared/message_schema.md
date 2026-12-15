# Message contract (Jetson -> Server)

All messages are JSON over MQTT, sent to the broker on the server
(default port 1883). Encoding: UTF-8.

**Changing this file = telling the whole team first.** Both sides depend on it.

## Topic `t4/detections` - events

Sent only when something **changes** (an object appears or disappears),
never every frame. The server stores each one in the database.

```json
{
  "object": "person",
  "confidence": 0.91,
  "event": "appeared",
  "timestamp": "2026-12-15T09:32:00.123",
  "device": "jetson-1"
}
```

| Field        | Type   | Notes                                                    |
|--------------|--------|----------------------------------------------------------|
| `object`     | string | One of the class names below                             |
| `confidence` | float  | 0.0-1.0, highest confidence seen for this object         |
| `event`      | string | `"appeared"` or `"disappeared"`                          |
| `timestamp`  | string | Local time, ISO 8601 with milliseconds, no time zone     |
| `device`     | string | Which Jetson sent it, e.g. `"jetson-1"`                  |

## Topic `t4/status` - current state

Sent about **once per second**. Used for the live counter
("people in the room now"). Not required to be stored.

```json
{
  "counts": {"person": 2, "cell phone": 0, "backpack": 1},
  "timestamp": "2026-12-15T09:32:01.004",
  "device": "jetson-1"
}
```

`counts` always contains every class, also those that are 0.

## Object classes

Placeholder until the team decides (all work with pretrained YOLO / COCO):

- `person`
- `cell phone`
- `backpack`

## Server notes

- Also store the server's own `received_at` time, in case the Jetson's
  clock is wrong.
- Ignore (and log) messages that are not valid JSON or miss a field,
  instead of crashing.
