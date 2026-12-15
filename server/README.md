# server/

Runs on the server computer: receives MQTT messages from the Jetson, stores
events in SQLite and serves the dashboard shown on the big screen.

## Files

| File            | Status  | Purpose                                                       |
|-----------------|---------|---------------------------------------------------------------|
| `db.py`         | done    | `EventDatabase`: the only code that talks SQL                 |
| `subscriber.py` | done    | Subscribes to `t4/detections` and `t4/status`, writes to DB   |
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

## Still planned

| File            | Purpose                                                       |
|-----------------|---------------------------------------------------------------|
| `app.py`        | Flask app: `/dashboard`, `/admin`, `/api/...`                  |
| `templates/`    | HTML for the dashboard and admin page                         |
| `static/`       | CSS, JS (e.g. Chart.js for graphs)                            |

## Server setup checklist

- Static IP, SSH with key login for each team member
- Mosquitto broker, port 1883 open on the local network only
- Subscriber and Flask app as `systemd` services so they start on boot
- Big screen opens `http://<server-ip>:5000/dashboard` in kiosk mode

Until the Jetson is ready, test with `tools/fake_publisher.py`.
