# jetson/

Runs on the Jetson Orin Nano: reads the camera, detects objects, shows the
analysis view (live feed with bounding boxes) and publishes metadata to the
server over MQTT.

## Planned files

| File           | Purpose                                                         |
|----------------|-----------------------------------------------------------------|
| `camera.py`    | Camera source (USB/CSI camera, or a video file for demos)       |
| `detector.py`  | `Detector` base class + `YoloDetector` (TensorRT engine)        |
| `tracker.py`   | Turns per-frame detections into appeared/disappeared events     |
| `publisher.py` | MQTT publisher following `shared/message_schema.md`             |
| `main.py`      | Wires it all together and draws the analysis view               |

## Rules

- Do **not** publish every frame. Publish an event only when something
  changes, and the status message about once per second.
- Support a video file as input, so the demo still works if the camera fails.
