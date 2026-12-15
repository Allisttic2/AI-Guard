# Architecture

```
[Camera] -> [Jetson Orin Nano] --MQTT/JSON--> [Server] ------------------> [Big screen]
            YOLO + TensorRT                    Mosquitto + subscriber       browser in kiosk mode
            Analysis view (boxes)              SQLite + Flask               showing /dashboard
                                               /dashboard and /admin
```

## Components

**Jetson Orin Nano** - heavy image analysis.
Camera -> `Detector` (YOLO, TensorRT) -> tracker that turns frames into
events -> MQTT publisher. Also shows the analysis view with bounding boxes.

**Server** - storage and presentation.
Mosquitto (MQTT broker) -> subscriber -> SQLite. Flask serves the
presentation view (live log, counter, graphs, alarm state) and the admin
page (alarm on/off, clear history).

**Big screen** - a browser in kiosk mode pointed at the server's dashboard.

## Why MQTT?

- Small, fast messages, made for devices sending data to a central point.
- The Jetson only needs to know the broker address; the dashboard can be
  restarted without the Jetson noticing.
- Easy to test: the fake publisher sends the same messages as the Jetson.

## Alarm logic

Handled on the server, so the admin toggle never needs to talk back to the
Jetson. Example rule: alarm armed + person detected = alert.

## Open decisions

- Final 3 object classes (current placeholder: person, cell phone, backpack)
- Whether Fri 18 Dec is the final presentation or a checkpoint
