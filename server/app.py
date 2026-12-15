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

from flask import Flask, g, jsonify, render_template_string, request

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
        return jsonify({
            "status": db.latest_status(),          # null until the Jetson has sent one
            "alarm_enabled": db.alarm_enabled(),
        })

    @app.get("/api/stats")
    def api_stats():
        db = get_db()
        return jsonify({
            "total_events": db.event_count(),
            "counts_per_object": db.counts_per_object(),
            "appearances_per_hour": db.appearances_per_hour(),
        })

    @app.get("/health")
    def health():
        return jsonify({"ok": True})

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5000, debug=True)
