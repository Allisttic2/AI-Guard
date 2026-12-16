# server/

Runs on the server computer: receives MQTT messages from the Jetson, stores
events in SQLite and serves the dashboard shown on the big screen.

## Files

| File            | Status  | Purpose                                                       |
|-----------------|---------|---------------------------------------------------------------|
| `db.py`         | done    | `EventDatabase`: the only code that talks SQL                 |
| `subscriber.py` | done    | Subscribes to `t4/detections` and `t4/status`, writes to DB   |
| `app.py`        | done    | Flask app: Hello World, `/admin` and the JSON API (below)     |
| `test_*.py`     | done    | Unit tests, no broker needed                                  |

## Running

```
pip install -r server/requirements.txt
python server/subscriber.py                        # on the server
python server/subscriber.py --host 100.111.64.81   # from a laptop, over Tailscale
python -m unittest discover -s server -v           # run the tests
```

The database is created as `server/ai_guard.db` (not in git). Use `--db` to
pick another file.

## Database tables

| Table           | Contents                                                  |
|-----------------|-----------------------------------------------------------|
| `events`        | Every detection event: object, event, confidence, timestamp (Jetson clock), received_at (server clock), device |
| `latest_status` | One row per device with the newest counts (live counter) |
| `settings`      | `alarm_enabled` (off by default)                          |

Bad messages (not JSON, missing fields, unknown event) are logged as a
warning and skipped. They never crash the subscriber.

## Web app routes

| Method | Route          | What it does                                                     |
|--------|----------------|------------------------------------------------------------------|
| GET    | `/`            | Hello World page with the event count                            |
| GET    | `/admin`       | Admin page: turn the alarm on/off, clear the history (Swedish UI)|
| GET    | `/api/events`  | Newest events first, `?limit=` 1-500 (default 50)                |
| GET    | `/api/status`  | `{"status": ..., "alarm_enabled": bool, "alert": bool}`          |
| GET    | `/api/stats`   | Total events, counts per object, appearances per hour            |
| POST   | `/api/alarm`   | Body `{"enabled": true}` or `{"enabled": false}`; else 400       |
| POST   | `/api/clear`   | Deletes all events, returns `{"deleted": <rows>}`                |
| GET    | `/health`      | `{"ok": true}`                                                   |

`alert` is the warning system: it is `true` when the alarm is on **and** the
latest status from the Jetson has `person` > 0. The admin page checks it every
2 seconds and shows a red warning. Clearing the history only empties `events`;
the live status and the alarm setting stay.

There is no login: anyone who can reach port 5000 (the Tailscale network) can
use `/admin`. Fine for the school demo, but don't open the port to the internet.

Try it from a laptop:

```
curl http://100.111.64.81:5000/api/status
curl -X POST -H "Content-Type: application/json" -d '{"enabled": true}' http://100.111.64.81:5000/api/alarm
```

## Still planned

| File            | Purpose                                                       |
|-----------------|---------------------------------------------------------------|
| `/dashboard`    | Presentation view for the big screen                          |
| `templates/`    | HTML for the dashboard and admin page                         |
| `static/`       | CSS, JS (e.g. Chart.js for graphs)                            |

## Server setup checklist

- Static IP, SSH with key login for each team member
- Mosquitto broker, port 1883 open on the local network only
- Subscriber and Flask app as `systemd` services so they start on boot
- Big screen opens `http://<server-ip>:5000/dashboard` in kiosk mode

Until the Jetson is ready, test with `tools/fake_publisher.py`.
