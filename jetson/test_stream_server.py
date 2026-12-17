"""Unit tests for jetson/stream_server.py (the MJPEG feed for the dashboard).

No OpenCV, camera or broker needed: the server only forwards JPEG bytes, and
the tests use tiny fake payloads.

Run from the repo root:  python -m unittest discover -s jetson -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest
import urllib.error
import urllib.request

JETSON_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, JETSON_DIR)

import classes  # noqa: E402
import stream_server  # noqa: E402

# A minimal 1x1 JPEG, enough to prove bytes travel end to end.
TINY_JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    b"\xff\xdb\x00C\x00" + bytes(range(1, 65)) + b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
    b"\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00"
    b"\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\xff\xc4\x00\xb5\x10\x00"
    b"\x02\x01\x03\x03\x02\x04\x03\x05\x05\x04\x04\x00\x00\x01\x7d\x01\x02"
    b"\x03\x11\x04\x05\x12!1A\x13Qa\x06" + bytes(range(0x14, 0x20)) + b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xd2\xcf \xff\xd9"
)


class StreamServerTests(unittest.TestCase):
    def setUp(self):
        self.server = stream_server.StreamServer(port=_free_port())
        self.server.start()
        self.base = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self):
        self.server.stop()

    def test_index_page_serves_html(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as response:
            body = response.read()
        self.assertEqual(response.status, 200)
        self.assertIn(b"<img", body)

    def test_stream_serves_latest_frame(self):
        self.server.update(TINY_JPEG)
        with urllib.request.urlopen(self.base + "/stream", timeout=5) as response:
            self.assertIn("multipart/x-mixed-replace", response.headers["Content-Type"])
            boundary = f"--{stream_server.BOUNDARY}".encode()
            # Read until the whole first frame has arrived. read1() returns as
            # soon as some bytes are available; read(n) would block waiting
            # for exactly n bytes of a stream that never ends.
            chunk = b""
            while TINY_JPEG not in chunk:
                piece = response.fp.read1(4096)
                if not piece:
                    break
                chunk += piece
        self.assertIn(boundary, chunk)
        self.assertIn(b"Content-Type: image/jpeg", chunk)
        self.assertIn(TINY_JPEG, chunk)

    def test_unknown_path_is_404(self):
        try:
            urllib.request.urlopen(self.base + "/nope", timeout=5)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 404)
        else:
            self.fail("expected a 404 for an unknown path")


class ClassControlEndpointTests(unittest.TestCase):
    def setUp(self):
        self.control = classes.ClassControl(["person", "cell phone", "bottle"])
        self.server = stream_server.StreamServer(port=_free_port(), class_control=self.control)
        self.server.start()
        self.base = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self):
        self.server.stop()

    def _get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as response:
            return json.loads(response.read())

    def _post(self, path, payload):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())

    def test_get_classes_returns_state(self):
        state = self._get("/classes")
        self.assertEqual(state["all"], ["person", "cell phone", "bottle"])
        self.assertEqual(state["enabled"], ["person", "cell phone", "bottle"])

    def test_post_classes_switches_detection(self):
        status, state = self._post("/classes", {"enabled": ["bottle"]})
        self.assertEqual(status, 200)
        self.assertEqual(state["enabled"], ["bottle"])
        self.assertEqual(self.control.active, ["bottle"])

    def test_post_classes_rejects_unknown(self):
        request = urllib.request.Request(
            self.base + "/classes",
            data=json.dumps({"enabled": ["spaceship"]}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 400)
        else:
            self.fail("expected a 400 for an unknown class")
        self.assertEqual(self.control.active, ["person", "cell phone", "bottle"])

    def test_responses_allow_cors(self):
        with urllib.request.urlopen(self.base + "/classes", timeout=5) as response:
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")


def _free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


if __name__ == "__main__":
    unittest.main()
