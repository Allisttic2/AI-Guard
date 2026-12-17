"""Camera source for the Jetson side: USB (V4L2), CSI or a video file.

The plan (jetson/README.md) requires video file support so the demo still
works if the camera fails. All sources yield BGR frames like cv2.VideoCapture.
"""

from __future__ import annotations

import glob
import os

import cv2
import numpy as np

CSI_PIPELINE = (
    "nvarguscamerasrc sensor-id={sensor_id} ! "
    "video/x-raw(memory:NVMM), width={width}, height={height}, framerate={framerate}/1 ! "
    "nvvidconv ! video/x-raw, format=BGRx ! videoconvert ! video/x-raw, format=BGR ! appsink"
)


class CameraError(RuntimeError):
    """Raised when no usable camera/video source could be opened."""


def list_usb_cameras() -> list[int]:
    """Indices of /dev/video* devices that OpenCV can actually open."""
    found = []
    for path in sorted(glob.glob("/dev/video*")):
        try:
            index = int(path[len("/dev/video") :])
        except ValueError:
            continue
        cap = cv2.VideoCapture(index, cv2.CAP_V4L2)
        ok = cap.isOpened()
        cap.release()
        if ok:
            found.append(index)
    return found


class CameraSource:
    """Reads BGR frames from a USB camera, CSI camera or a video file.

    source:
        "auto"  try every USB camera that is plugged in
        "usb"   a specific USB camera index (/dev/videoN)
        "csi"   the CSI ribbon camera via nvarguscamerasrc (GStreamer)
        "video" a video file (supports --loop for demos)
    """

    def __init__(
        self,
        source: str = "auto",
        usb_index: int = 0,
        video_path: str | None = None,
        loop: bool = False,
        width: int = 1280,
        height: int = 720,
        framerate: int = 30,
        sensor_id: int = 0,
    ):
        if source not in ("auto", "usb", "csi", "video"):
            raise ValueError(f"Unknown source {source!r}")
        self.source = source
        self.usb_index = usb_index
        self.video_path = video_path
        self.loop = loop
        self.width = width
        self.height = height
        self.framerate = framerate
        self.sensor_id = sensor_id
        self.description = ""
        self._cap: cv2.VideoCapture | None = None

    def open(self) -> None:
        if self.source == "video":
            self._open_video()
        elif self.source == "csi":
            self._open_csi()
        else:
            self._open_usb()
        if self._cap is None or not self._cap.isOpened():
            self.release()
            raise CameraError(self._failure_hint())
        print(f"camera opened: {self.description}")

    def _open_video(self) -> None:
        if not self.video_path or not os.path.exists(self.video_path):
            raise CameraError(f"Video file not found: {self.video_path}")
        self._cap = cv2.VideoCapture(self.video_path)
        self.description = f"video file {self.video_path}" + (" (looping)" if self.loop else "")

    def _open_csi(self) -> None:
        pipeline = CSI_PIPELINE.format(
            sensor_id=self.sensor_id,
            width=self.width,
            height=self.height,
            framerate=self.framerate,
        )
        self._cap = cv2.VideoCapture(pipeline, cv2.CAP_GSTREAMER)
        self.description = (
            f"CSI camera (sensor {self.sensor_id}, {self.width}x{self.height}@{self.framerate})"
        )

    def _open_usb(self) -> None:
        indices = [self.usb_index] if self.source == "usb" else list_usb_cameras()
        if not indices:
            self._cap = None
            return
        for index in indices:
            cap = cv2.VideoCapture(index, cv2.CAP_V4L2)
            if not cap.isOpened():
                cap.release()
                continue
            # Best effort: MJPG carries far less USB bandwidth than the
            # default uncompressed format, so cameras usually deliver more
            # fps and higher resolutions with it (tested: 640x480 YUYV ->
            # 1280x720 MJPG at the same delivery rate). Cameras may refuse
            # any of these settings; the defaults then stay in effect.
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            cap.set(cv2.CAP_PROP_FPS, self.framerate)
            self._cap = cap
            self.description = f"USB camera /dev/video{index}"
            return

    def _failure_hint(self) -> str:
        if self.source == "video":
            return f"Could not open video file {self.video_path}"
        if self.source == "csi":
            return (
                "Could not open the CSI camera. Is a ribbon camera connected and "
                "enabled? (see jetson/README.md)"
            )
        found = sorted(glob.glob("/dev/video*"))
        return (
            "No USB camera found"
            + (f" (only {', '.join(found)} present)" if found else " (no /dev/video* devices)")
            + ". Plug in a webcam, or use --video PATH for a demo without a camera."
        )

    def read(self) -> np.ndarray | None:
        """Next BGR frame, or None at the end of the input."""
        if self._cap is None:
            raise CameraError("Camera source is not open")
        ok, frame = self._cap.read()
        if not ok and self.loop and self.source == "video":
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = self._cap.read()
        return frame if ok else None

    def release(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __enter__(self) -> "CameraSource":
        self.open()
        return self

    def __exit__(self, *exc_info) -> None:
        self.release()