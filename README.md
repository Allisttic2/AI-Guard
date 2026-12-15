# AI-Guard

Intelligent surveillance system for T4 (Te4 school project).

A Jetson Orin Nano detects objects in real time from a camera and sends
metadata over MQTT to a server. The server stores the events in SQLite and
shows a dashboard on the big screen.

```
[Camera] -> [Jetson Orin Nano] --MQTT/JSON--> [Server] ------------------> [Big screen]
            YOLO + TensorRT                    Mosquitto + subscriber       browser in kiosk mode
            Analysis view (boxes)              SQLite + Flask               showing /dashboard
                                               /dashboard and /admin
```

## Repo layout

| Folder    | What lives there                                              |
|-----------|---------------------------------------------------------------|
| `jetson/` | Camera, detector classes, analysis view, MQTT publisher       |
| `server/` | MQTT subscriber, SQLite, Flask dashboard + admin page         |
| `shared/` | The message contract between Jetson and server                |
| `tools/`  | Dev helpers, e.g. the fake publisher                          |
| `docs/`   | Architecture, presentation material                           |

## Message contract

See [shared/message_schema.md](shared/message_schema.md). Don't change it
without telling the whole team.

## Working without the Jetson

The fake publisher sends realistic test messages so the server and dashboard
can be built before the AI part is ready:

```
pip install -r tools/requirements.txt
python tools/fake_publisher.py --host <server-ip>
python tools/fake_publisher.py --stdout     # no broker needed, just prints
```

## Git workflow

- `main` should always work. Work on a branch and open a pull request.
- Small commits with clear messages.
