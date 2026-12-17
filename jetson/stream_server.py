"""Tiny MJPEG server that shares the latest annotated frame with the dashboard.

The Jetson pipeline already draws the analysis view (bounding boxes + status
bar); this module JPEG-encodes that frame at a modest rate and serves it as a
multipart MJPEG stream, so the dashboard can show the *analyzed* feed instead
of the browser's local webcam.

It also exposes a small JSON control API when a class control is attached:
    GET  /classes  -> {"all": [...], "enabled": [...]}
    POST /classes  -> body {"enabled": [...]} switches the detected classes
The dashboard uses it to toggle detection per class from the browser.

Only the standard library is used (no OpenCV here): main.py passes finished
JPEG bytes to update(). Runs on port 8080 by default; reachable tailnet-wide
as http://<jetson>:8080/ (see jetson/README.md).
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BOUNDARY = "ai-guard-frame"
INDEX_PAGE = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>AI-Guard Jetson stream</title>
<style>body{margin:0;background:#091b12;color:#d1fae5;font-family:system-ui,sans-serif;
display:grid;place-items:center;min-height:100vh}img{max-width:100%;display:block}</style>
</head>
<body><img src="/stream" alt="AI-Guard live stream"></body>
</html>
"""


class StreamServer:
    """Serves the newest JPEG via update(); callers never block on clients.

    `class_control` is optional: anything with state()/apply(enabled) (see
    classes.ClassControl) enables the /classes endpoints.
    """

    def __init__(self, port: int = 8080, class_control=None):
        self.port = port
        self._class_control = class_control
        self._lock = threading.Lock()
        self._frame: bytes | None = None
        self._version = 0
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://0.0.0.0:{self.port}/stream"

    def update(self, jpeg: bytes) -> None:
        """Share a new frame. Cheap: just swaps the buffer under a lock."""
        with self._lock:
            self._frame = jpeg
            self._version += 1

    def start(self) -> None:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # keep the pipeline log clean
                pass

            def _cors(self):
                # The dashboard runs on another host (te4) and talks to the
                # nano directly over tailscale; it is a trusted tailnet, so a
                # wildcard origin is fine here.
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")

            def _json(self, status: int, payload: dict):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self._cors()
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):
                self.send_response(204)
                self._cors()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                if self.path == "/stream":
                    server._handle_stream(self)
                elif self.path == "/classes" and server._class_control is not None:
                    self._json(200, server._class_control.state())
                elif self.path in ("/", "/index.html"):
                    body = INDEX_PAGE.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self._cors()
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_error(404)

            def do_POST(self):
                if self.path != "/classes" or server._class_control is None:
                    self.send_error(404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    data = json.loads(self.rfile.read(length) or b"{}")
                    enabled = data["enabled"]
                    if not isinstance(enabled, list) or not all(isinstance(c, str) for c in enabled):
                        raise ValueError('send JSON {"enabled": ["person", ...]}')
                    server._class_control.apply(enabled)
                except (ValueError, TypeError, KeyError) as exc:
                    self._json(400, {"error": str(exc)})
                    return
                self._json(200, server._class_control.state())

        self._httpd = ThreadingHTTPServer(("0.0.0.0", self.port), Handler)
        self._httpd.daemon_threads = True
        # One handler per connection; the MJPEG loop holds its thread open.
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def _handle_stream(self, handler: BaseHTTPRequestHandler) -> None:
        handler.send_response(200)
        handler.send_header(
            "Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}"
        )
        handler.send_header("Cache-Control", "no-cache")
        handler.end_headers()

        last_version = -1
        try:
            while True:
                with self._lock:
                    frame, version = self._frame, self._version
                if frame is None or version == last_version:
                    time.sleep(0.05)  # no new frame yet; poll briefly
                    continue
                last_version = version
                handler.wfile.write(
                    f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                    f"Content-Length: {len(frame)}\r\n\r\n".encode()
                )
                handler.wfile.write(frame)
                handler.wfile.write(b"\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass  # the dashboard closed the tab or navigated away


def main() -> None:
    """Manual smoke test on the Jetson: streams a test pattern until Ctrl-C."""
    import sys

    try:
        import cv2
        import numpy as np
    except ImportError:
        print(
            "The built-in smoke test needs OpenCV (available on the Jetson). "
            "Run main.py there, or the unit tests on any machine.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    server = StreamServer(port)
    server.start()
    print(f"streaming a test pattern on port {port} (Ctrl-C to stop)")
    try:
        start = time.monotonic()
        while True:
            t = time.monotonic() - start
            frame = np.zeros((360, 640, 3), dtype=np.uint8)
            frame[:, :, 1] = np.linspace(0, 255, 640, dtype=np.uint8)
            cv2.putText(frame, f"AI-Guard test pattern  t={t:.1f}s", (20, 190),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
            ok, jpeg = cv2.imencode(".jpg", frame)
            if ok:
                server.update(jpeg.tobytes())
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.stop()


if __name__ == "__main__":
    main()
