# jetson/

Runs on the Jetson Orin Nano: reads the camera, detects objects, shows the
analysis view (live feed with bounding boxes) and publishes metadata to the
server over MQTT.

## Files

| File              | Status | Purpose                                                      |
|-------------------|--------|--------------------------------------------------------------|
| `camera.py`       | done   | Camera source (USB/CSI camera, or a video file for demos)    |
| `detector.py`     | done   | `Detector` base class + `YoloDetector` (TensorRT engine)     |
| `tracker.py`      | done   | Turns per-frame detections into appeared/disappeared events  |
| `publisher.py`    | done   | MQTT publisher following `shared/message_schema.md`          |
| `stream_server.py` | done  | MJPEG server + `/classes` control API for the dashboard      |
| `classes.py`      | done   | Runtime on/off switching of the detected object classes      |
| `main.py`         | done   | Wires it all together, draws the analysis view and streams   |
| `build_engine.sh` | done   | Downloads YOLO, exports ONNX, compiles the TensorRT engine   |
| `test_*.py`       | done   | Unit tests; no camera, broker or model needed                |

## Setup (on the Jetson)

```
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r jetson/requirements.txt
jetson/build_engine.sh
```

numpy, OpenCV and TensorRT come from JetPack, so only paho-mqtt is installed
on top. If `ensurepip` is missing, create the venv with `--without-pip` and
bootstrap pip with get-pip.py (build_engine.sh does this automatically).
The engine is compiled once into `models/` and stays out of git.

## Running

```
.venv/bin/python jetson/main.py                       # USB camera, broker on the server (default)
.venv/bin/python jetson/main.py --csi                 # CSI ribbon camera
.venv/bin/python jetson/main.py --video demo.mp4      # video file fallback
.venv/bin/python jetson/main.py --dry-run --no-view   # print messages, no broker
.venv/bin/python -m unittest discover -s jetson -v    # unit tests, from the repo root
```

Defaults: broker `100.111.64.81:1883` (the team server over Tailscale),
device name `jetson-1`, classes person / cell phone / backpack. Override with
`--host`, `--device` and `--classes`. The analysis view opens on the Jetson's
own monitor; with no display it keeps running headless (`--save-frames DIR`
writes annotated JPEGs so the output can be inspected).

## MJPEG stream for the dashboard

While `main.py` runs it also serves the analyzed feed (bounding boxes +
status bar) as MJPEG on port 8080: open `http://<jetson>:8080/` in a browser
over Tailscale, or point the dashboard's *Jetson-kamera* view at
`http://<jetson>:8080/stream` (the dashboard defaults to
`http://100.112.167.53:8080/stream`, editable in Adminläge). Tune with
`--stream-port`, `--stream-fps` (default 10) or disable with `--no-stream`.
Note: if the dashboard is ever served over HTTPS, browsers block the plain
HTTP stream as mixed content — serve the stream over HTTPS too (e.g. the
same `tailscale serve` setup) in that case.

## Toggling classes from the dashboard

The detected classes (default: person, cell phone, backpack, handbag,
suitcase, laptop, bottle) can be switched on/off at runtime. The stream
server exposes a small JSON API on the same port:

```
GET  /classes              -> {"all": [...], "enabled": [...]}
POST /classes              -> body {"enabled": ["person", ...]} switches them
```

The dashboard's Adminläge has a toggle for each class and uses exactly this
API (directly from the browser, no server in between). Disabling a class
stops new detections; objects already being tracked publish their last
"disappeared" event after the normal grace period.

## Rules

- Do **not** publish every frame. Publish an event only when something
  changes, and the status message about once per second.
- Support a video file as input, so the demo still works if the camera fails.