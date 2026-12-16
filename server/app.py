"""Flask web app for the server: Hello World page + JSON API for the dashboard.

The dashboard (presentation view on the big screen) will fetch data from the
/api/... routes. Everything is read through EventDatabase in db.py.

Run for development (auto-reload, only for testing):
    python server/app.py
On the server it runs under waitress, see deploy/ai-guard-web.service.
"""

from __future__ import annotations

import socket
from datetime import datetime
from pathlib import Path

from flask import Flask, g, jsonify, render_template_string, request, send_from_directory

from db import DEFAULT_DB_PATH, EventDatabase

HELLO_PAGE = """<!doctype html>
<html lang="sv">
<head>
  <meta charset="utf-8">
  <title>AI-Guard</title>
  <style>
    body { margin: 0; min-height: 100vh; display: grid; place-items: center;
           background: #0f172a; color: #e2e8f0; font-family: system-ui, sans-serif; }
    main { text-align: center; padding: 1rem; }
    h1 { font-size: clamp(2rem, 6vw, 5rem); margin: 0 0 .5rem; }
    p { font-size: clamp(1rem, 2.5vw, 2rem); color: #94a3b8; margin: .4rem 0; }
    .ok { color: #4ade80; }
  </style>
</head>
<body>
  <main>
    <h1>Hello World från AI-Guard</h1>
    <p class="ok">Servern {{ host }} svarar</p>
    <p>Händelser i databasen: <strong>{{ event_count }}</strong></p>
    <p>Servertid: {{ now }}</p>
  </main>
</body>
</html>
"""

ADMIN_PAGE = """<!doctype html>
<html lang="sv">
<head>
  <meta charset="utf-8">
  <title>AI-Guard Admin</title>
  <style>
    body { margin: 0; min-height: 100vh; display: grid; place-items: center;
           background: #0f172a; color: #e2e8f0; font-family: system-ui, sans-serif; }
    main { text-align: center; padding: 1rem; max-width: 40rem; }
    h1 { font-size: clamp(2rem, 5vw, 3.5rem); margin: 0 0 1rem; }
    p { font-size: clamp(1rem, 2vw, 1.5rem); color: #94a3b8; margin: .6rem 0; }
    .on { color: #4ade80; }
    .off { color: #f87171; }
    button { font-size: 1.2rem; padding: .7rem 1.4rem; margin: .5rem; border: 0;
             border-radius: .5rem; cursor: pointer; color: #0f172a; background: #e2e8f0; }
    button.danger { background: #f87171; }
    #alert { display: none; background: #dc2626; color: white; font-weight: bold;
             padding: 1rem; border-radius: .5rem; font-size: 1.5rem; margin-bottom: 1rem; }
    #message { min-height: 1.5em; }
  </style>
</head>
<body>
  <main>
    <div id="alert">VARNING: person upptäckt medan larmet är på!</div>
    <h1>AI-Guard Admin</h1>
    <p>Larmet är: <strong id="alarm-state" class="{{ 'on' if alarm_enabled else 'off' }}">{{ 'PÅ' if alarm_enabled else 'AV' }}</strong></p>
    <button id="toggle">{{ 'Stäng av larmet' if alarm_enabled else 'Sätt på larmet' }}</button>
    <p>Händelser i historiken: <strong id="event-count">{{ event_count }}</strong></p>
    <button id="clear" class="danger">Rensa historik</button>
    <p id="message"></p>
  </main>
  <script>
    let alarmEnabled = {{ 'true' if alarm_enabled else 'false' }};

    function showAlarm() {
      const state = document.getElementById("alarm-state");
      state.textContent = alarmEnabled ? "PÅ" : "AV";
      state.className = alarmEnabled ? "on" : "off";
      document.getElementById("toggle").textContent =
        alarmEnabled ? "Stäng av larmet" : "Sätt på larmet";
    }

    async function post(url, body) {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
      });
      if (!response.ok) throw new Error("Servern svarade " + response.status);
      return response.json();
    }

    document.getElementById("toggle").onclick = async () => {
      try {
        const data = await post("/api/alarm", { enabled: !alarmEnabled });
        alarmEnabled = data.alarm_enabled;
        showAlarm();
        refresh();
      } catch (err) {
        document.getElementById("message").textContent = "Fel: " + err.message;
      }
    };

    document.getElementById("clear").onclick = async () => {
      if (!confirm("Vill du verkligen radera all historik? Det går inte att ångra.")) return;
      try {
        const data = await post("/api/clear");
        document.getElementById("event-count").textContent = 0;
        document.getElementById("message").textContent = data.deleted + " händelser raderades.";
      } catch (err) {
        document.getElementById("message").textContent = "Fel: " + err.message;
      }
    };

    // The warning system: ask the server every 2 seconds if we should alert.
    async function refresh() {
      try {
        const status = await (await fetch("/api/status")).json();
        alarmEnabled = status.alarm_enabled;
        showAlarm();
        document.getElementById("alert").style.display = status.alert ? "block" : "none";
        const stats = await (await fetch("/api/stats")).json();
        document.getElementById("event-count").textContent = stats.total_events;
      } catch (err) { /* server briefly away: try again next time */ }
    }
    setInterval(refresh, 2000);
  </script>
</body>
</html>
"""


def should_alert(alarm_enabled: bool, status: dict | None) -> bool:
    """The warning rule: alarm is on AND the camera currently sees a person."""
    if not alarm_enabled or status is None:
        return False
    return status.get("counts", {}).get("person", 0) > 0


def create_app(db_path: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or str(DEFAULT_DB_PATH)

    def get_db() -> EventDatabase:
        # One connection per request: SQLite connections can't be shared
        # between the web server's threads.
        if "db" not in g:
            g.db = EventDatabase(app.config["DB_PATH"])
        return g.db

    @app.teardown_appcontext
    def close_db(exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.get("/")
    def hello():
        return render_template_string(
            HELLO_PAGE,
            host=socket.gethostname(),
            event_count=get_db().event_count(),
            now=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

    @app.get("/api/events")
    def api_events():
        limit = request.args.get("limit", default=50, type=int)
        limit = max(1, min(limit, 500))
        return jsonify(get_db().recent_events(limit))

    @app.get("/api/status")
    def api_status():
        db = get_db()
        status = db.latest_status()                # None until the Jetson has sent one
        enabled = db.alarm_enabled()
        return jsonify({
            "status": status,
            "alarm_enabled": enabled,
            "alert": should_alert(enabled, status),
        })

    @app.get("/api/stats")
    def api_stats():
        db = get_db()
        return jsonify({
            "total_events": db.event_count(),
            "counts_per_object": db.counts_per_object(),
            "appearances_per_hour": db.appearances_per_hour(),
        })

    @app.get("/admin")
    def admin():
        db = get_db()
        return render_template_string(
            ADMIN_PAGE,
            alarm_enabled=db.alarm_enabled(),
            event_count=db.event_count(),
        )

    @app.post("/api/alarm")
    def api_alarm():
        data = request.get_json(silent=True)       # None if the body isn't JSON
        enabled = data.get("enabled") if isinstance(data, dict) else None
        # Only real JSON true/false: "yes", 1 or a missing value are mistakes.
        if not isinstance(enabled, bool):
            return jsonify({"error": 'send JSON {"enabled": true} or {"enabled": false}'}), 400
        db = get_db()
        db.set_alarm_enabled(enabled)
        return jsonify({"alarm_enabled": db.alarm_enabled()})

    @app.post("/api/clear")
    def api_clear():
        return jsonify({"deleted": get_db().clear_events()})

    @app.get("/health")
    def health():
        return jsonify({"ok": True})

    dashboard_dir = Path(__file__).resolve().parent.parent / "dashboard" / "dist"

    @app.get("/dashboard")
    @app.get("/dashboard/")
    def dashboard():
        return send_from_directory(dashboard_dir, "index.html")

    @app.get("/dashboard/<path:filename>")
    def dashboard_assets(filename: str):
        return send_from_directory(dashboard_dir, filename)

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5000, debug=True)