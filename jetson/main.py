"""Wires the Jetson side together: camera -> detector -> tracker -> MQTT.

Also draws the analysis view (live feed with bounding boxes) when a display
is available, and serves the same analyzed feed as an MJPEG stream (port
8080 by default) so the dashboard can show it tailnet-wide.

Examples:
    python jetson/main.py                            # USB camera, publish to the server
    python jetson/main.py --csi                      # CSI ribbon camera
    python jetson/main.py --video demo.mp4 --loop    # video file fallback
    python jetson/main.py --dry-run                  # print messages, no broker
    python jetson/main.py --no-view --host localhost # headless, local broker

The broker default is the team server over Tailscale (te4, 100.111.64.81);
override with --host. The device name defaults to "jetson-1" (see
shared/message_schema.md).
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import camera  # noqa: E402
import classes  # noqa: E402
import detector  # noqa: E402
import publisher  # noqa: E402
import stream_server  # noqa: E402
import tracker  # noqa: E402

# The team server (te4) over Tailscale; the Mosquitto broker listens on 1883.
DEFAULT_BROKER_HOST = "100.111.64.81"
DEFAULT_DEVICE = "jetson-1"

BOX_COLORS = {
    "person": (0, 200, 0),
    "cell phone": (0, 200, 200),
    "backpack": (200, 100, 0),
    "handbag": (180, 105, 255),
    "suitcase": (0, 165, 255),
    "laptop": (200, 0, 160),
    "bottle": (255, 255, 0),
}
FALLBACK_COLOR = (160, 160, 160)
WINDOW_NAME = "AI-Guard"


def _ensure_display() -> bool:
    """Find a usable X display (the Jetson desktop session), if any."""
    if os.environ.get("DISPLAY"):
        return True
    for sock in sorted(glob.glob("/tmp/.X11-unix/X*")):
        auth = f"/run/user/{os.getuid()}/gdm/Xauthority"
        if os.access(auth, os.R_OK):
            os.environ.setdefault("XAUTHORITY", auth)
        os.environ["DISPLAY"] = ":" + sock.rsplit("X", 1)[-1]
        return True
    return False


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    src = p.add_argument_group("input source")
    src.add_argument("--video", metavar="PATH", help="use a video file instead of a camera")
    src.add_argument("--loop", action="store_true", help="loop the video file")
    src.add_argument("--csi", action="store_true", help="use the CSI ribbon camera")
    src.add_argument("--usb", type=int, metavar="N",
                       help="use USB camera /dev/videoN (default: auto-detect)")

    det = p.add_argument_group("detector")
    det.add_argument("--engine", default=detector.DEFAULT_ENGINE, help="TensorRT engine path")
    det.add_argument("--classes", nargs="+", default=detector.DEFAULT_CLASSES,
                     help="object classes to keep (default: %(default)s)")
    det.add_argument("--conf", type=float, default=0.25,
                     help="confidence threshold (default: %(default)s)")

    trk = p.add_argument_group("tracker")
    trk.add_argument("--grace-frames", type=int, default=tracker.DEFAULT_GRACE_FRAMES,
                     help="frames an object may be missing before 'disappeared' "
                          "(default: %(default)s)")

    mqtt_g = p.add_argument_group("mqtt")
    mqtt_g.add_argument("--host", default=DEFAULT_BROKER_HOST,
                        help="MQTT broker address (default: %(default)s)")
    mqtt_g.add_argument("--port", type=int, default=1883,
                        help="MQTT broker port (default: %(default)s)")
    mqtt_g.add_argument("--device", default=DEFAULT_DEVICE,
                        help="device name in messages (default: %(default)s)")
    mqtt_g.add_argument("--dry-run", action="store_true",
                        help="print messages instead of publishing")

    view = p.add_argument_group("analysis view")
    view.add_argument("--no-view", action="store_true", help="do not open a window")
    view.add_argument("--save-frames", metavar="DIR",
                      help="write annotated frames as JPEGs to DIR")
    view.add_argument("--save-every", type=int, default=15,
                      help="write every Nth frame (default: %(default)s)")

    stream = p.add_argument_group("mjpeg stream")
    stream.add_argument("--no-stream", action="store_true",
                        help="do not serve the analyzed feed over HTTP")
    stream.add_argument("--stream-port", type=int, default=8080,
                        help="port for the MJPEG stream (default: %(default)s)")
    stream.add_argument("--stream-fps", type=float, default=10.0,
                        help="frames per second of the stream (default: %(default)s)")

    p.add_argument("--status-interval", type=float, default=1.0,
                   help="seconds between status messages (default: %(default)s)")
    p.add_argument("--duration", type=float, help="stop after this many seconds (for tests)")
    return p.parse_args(argv)


def _open_source(args) -> camera.CameraSource:
    if args.video:
        return camera.CameraSource("video", video_path=args.video, loop=args.loop)
    if args.csi:
        return camera.CameraSource("csi")
    if args.usb is not None:
        return camera.CameraSource("usb", usb_index=args.usb)
    return camera.CameraSource("auto")


def _draw(frame, detections, counts, args, fps, active_classes) -> np.ndarray:
    annotated = frame.copy()
    for det in detections:
        color = BOX_COLORS.get(det.class_name, FALLBACK_COLOR)
        x1, y1, x2, y2 = (int(round(v)) for v in det.bbox)
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        label = f"{det.class_name} {det.confidence:.2f}"
        (tw, th), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
        ty = y1 - 6 if y1 - th - 8 > 0 else y1 + th + 10
        cv2.rectangle(annotated, (x1, ty - th - 4), (x1 + tw + 6, ty + baseline), color, -1)
        cv2.putText(annotated, label, (x1 + 3, ty - 2),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)

    summary = "  ".join(f"{name}: {counts.get(name, 0)}" for name in active_classes)
    bar = f"{args.device} | {summary} | {fps:4.1f} fps | broker {args.host}:{args.port}"
    cv2.rectangle(annotated, (0, 0), (annotated.shape[1], 28), (0, 0, 0), -1)
    cv2.putText(annotated, bar, (8, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                (255, 255, 255), 1, cv2.LINE_AA)
    return annotated


def main(argv=None) -> int:
    args = parse_args(argv)

    try:
        source = _open_source(args)
        source.open()
    except camera.CameraError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # One mutable class list shared by detector, tracker, overlay and the
    # dashboard's /classes control endpoint.
    control = classes.ClassControl(args.classes)

    try:
        det = detector.YoloDetector(
            engine_path=args.engine, classes=control.active, conf_threshold=args.conf
        )
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        source.release()
        return 1

    print(f"source:   {source.description}")
    print(f"detector: {os.path.basename(args.engine)}  classes={args.classes}  conf>={args.conf}")

    if args.dry_run:
        sink = publisher.StdoutSink()
        print("dry run: printing messages instead of publishing")
    else:
        try:
            sink = publisher.MqttSink(args.host, args.port)
        except Exception as exc:
            print(f"error: cannot reach MQTT broker {args.host}:{args.port}: {exc}",
                  file=sys.stderr)
            print("hint: check the broker is running on the server and that "
                  "'tailscale status' shows the server as online", file=sys.stderr)
            source.release()
            det.close()
            return 1
        print(f"broker:   {args.host}:{args.port}  device={args.device}")

    pub = publisher.Publisher(sink, args.device)
    trk = tracker.EventTracker(control.active, grace_frames=args.grace_frames)

    show_view = False
    if not args.no_view:
        if _ensure_display():
            try:
                cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
                show_view = True
            except cv2.error:
                print("warning: cannot open a window; continuing without the analysis view",
                      file=sys.stderr)
        else:
            print("warning: no display found; continuing without the analysis view "
                  "(use --save-frames to inspect the output)", file=sys.stderr)

    streamer = None
    if not args.no_stream:
        streamer = stream_server.StreamServer(args.stream_port, class_control=control)
        try:
            streamer.start()
        except OSError as exc:
            print(f"warning: cannot bind the stream port {args.stream_port}: {exc}; "
                  "continuing without the stream", file=sys.stderr)
            streamer = None
    if streamer is not None:
        print(f"stream:   the analyzed feed is served on port {args.stream_port} "
              f"(http://<this-host>:{args.stream_port}/)")

    save_dir = None
    if args.save_frames:
        save_dir = args.save_frames
        os.makedirs(save_dir, exist_ok=True)
        print(f"frames:   saving annotated JPEGs to {save_dir} every {args.save_every} frames")

    start = time.monotonic()
    last_status = start - args.status_interval  # send the first status immediately
    fps_ema = 0.0
    prev_loop = start
    frame_no = 0
    next_stream = start  # first stream frame goes out immediately
    try:
        while True:
            frame = source.read()
            if frame is None:
                print("end of input")
                break
            now = time.monotonic()
            if args.duration is not None and now - start >= args.duration:
                break

            detections = det.detect(frame)
            for ev in trk.update(detections):
                pub.publish_event(ev.object, ev.event, ev.confidence)
            # fps of the whole loop (camera read + detect + view drawing),
            # not just the detector, so the overlay is honest.
            loop_fps = 1.0 / (now - prev_loop) if now > prev_loop else 0.0
            fps_ema = loop_fps if fps_ema == 0.0 else fps_ema * 0.9 + loop_fps * 0.1
            prev_loop = now

            if now - last_status >= args.status_interval:
                pub.publish_status(trk.counts())
                last_status = now

            if show_view or save_dir or streamer is not None:
                annotated = _draw(frame, detections, trk.counts(), args, fps_ema,
                                  control.active)
                if streamer is not None and now >= next_stream:
                    ok, jpeg = cv2.imencode(".jpg", annotated,
                                            [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok:
                        streamer.update(jpeg.tobytes())
                    next_stream = now + 1.0 / args.stream_fps
                if show_view:
                    cv2.imshow(WINDOW_NAME, annotated)
                    key = cv2.waitKey(1) & 0xFF
                    if key in (ord("q"), 27):
                        print("stopped by user (q/ESC)")
                        break
                if save_dir and frame_no % args.save_every == 0:
                    cv2.imwrite(os.path.join(save_dir, f"frame_{frame_no:05d}.jpg"), annotated)
            frame_no += 1
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        try:
            pub.publish_status(trk.counts())  # let the dashboard see zeros after stopping
        except Exception:
            pass
        pub.close()
        det.close()
        source.release()
        if streamer is not None:
            streamer.stop()
        if show_view:
            cv2.destroyAllWindows()

    print(f"processed {frame_no} frames")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())