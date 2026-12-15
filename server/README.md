# server/

Runs on the server computer: receives MQTT messages from the Jetson, stores
events in SQLite and serves the dashboard shown on the big screen.

## Planned files

| File            | Purpose                                                       |
|-----------------|---------------------------------------------------------------|
| `subscriber.py` | Subscribes to `t4/detections` and `t4/status`, writes to DB   |
| `db.py`         | SQLite access (events table, clear history)                   |
| `app.py`        | Flask app: `/dashboard`, `/admin`, `/api/...`                  |
| `templates/`    | HTML for the dashboard and admin page                         |
| `static/`       | CSS, JS (e.g. Chart.js for graphs)                            |

## Server setup checklist

- Static IP, SSH with key login for each team member
- Mosquitto broker, port 1883 open on the local network only
- Subscriber and Flask app as `systemd` services so they start on boot
- Big screen opens `http://<server-ip>:5000/dashboard` in kiosk mode

Until the Jetson is ready, test with `tools/fake_publisher.py`.
