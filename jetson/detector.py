"""Object detection with YOLO running on a TensorRT engine.

The engine (jetson/models/*.engine) is built from an ONNX export by
jetson/build_engine.sh. Only the classes from shared/message_schema.md are
kept (default: person, cell phone, backpack).

Inference runs on the Jetson GPU through the TensorRT Python API. CUDA
memory is handled with a small ctypes wrapper around the CUDA driver API,
so no PyTorch or CUDA-Python dependency is needed at runtime.
"""

from __future__ import annotations

import ctypes
import json
import os
from dataclasses import dataclass

import cv2
import numpy as np
import tensorrt as trt

JETSON_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(JETSON_DIR, "models")
# s over n: on the Orin Nano with a USB webcam the end-to-end fps is the same
# (camera-bound) while recall is better; m costs ~8 e2e fps for little gain.
DEFAULT_ENGINE = os.path.join(MODELS_DIR, "yolo11s_fp16.engine")

# Classes from shared/message_schema.md (placeholders until the team decides),
# plus the bag/electronics classes that proved useful for entrance cameras.
# The dashboard can switch any of them on/off at runtime (classes.ClassControl).
DEFAULT_CLASSES = ["person", "cell phone", "backpack", "handbag", "suitcase", "laptop", "bottle"]

# Fallback COCO id -> name for the target classes. Verified against
# ultralytics' model.names when the engine was built (see build_engine.sh).
# The full mapping is read from models/coco_names.json when present.
FALLBACK_COCO_NAMES = {0: "person", 24: "backpack", 67: "cell phone"}


@dataclass
class Detection:
    """One bounding box: class name, confidence 0-1, bbox as (x1, y1, x2, y2)."""

    class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]


class Detector:
    """Base class. Subclasses implement detect(frame_bgr) -> list[Detection]."""

    def detect(self, frame: np.ndarray) -> list[Detection]:
        raise NotImplementedError

    def close(self) -> None:
        pass


def _load_coco_names() -> dict[int, str]:
    path = os.path.join(MODELS_DIR, "coco_names.json")
    if os.path.exists(path):
        with open(path) as f:
            return {int(k): v for k, v in json.load(f).items()}
    return dict(FALLBACK_COCO_NAMES)


def _letterbox(image: np.ndarray, size: int):
    """Resize keeping the aspect ratio, pad with gray. Returns (canvas, scale, dx, dy)."""
    h, w = image.shape[:2]
    scale = min(size / h, size / w)
    nh, nw = int(round(h * scale)), int(round(w * scale))
    resized = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    dx, dy = (size - nw) // 2, (size - nh) // 2
    canvas[dy : dy + nh, dx : dx + nw] = resized
    return canvas, scale, float(dx), float(dy)


class _CudaDriver:
    """Minimal CUDA driver API wrapper: primary context, stream, device buffers.

    Functions are bound through their versioned (_v2) symbols when they
    exist: on this driver the unversioned aliases are stale stubs
    (cuMemAlloc returns CUDA_ERROR_INVALID_CONTEXT even with a current
    context, while cuMemAlloc_v2 works).
    """

    def __init__(self, device_id: int = 0):
        self._lib = ctypes.CDLL("libcuda.so.1")

        def bind(name, argtypes):
            fn = getattr(self._lib, name + "_v2", None)
            if fn is None:
                fn = getattr(self._lib, name)
            fn.argtypes = argtypes
            fn.restype = ctypes.c_int
            return fn

        self._cu_init = bind("cuInit", [ctypes.c_uint])
        self._cu_device_get = bind("cuDeviceGet", [ctypes.POINTER(ctypes.c_int), ctypes.c_int])
        self._cu_ctx_retain = bind(
            "cuDevicePrimaryCtxRetain", [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
        )
        self._cu_ctx_set = bind("cuCtxSetCurrent", [ctypes.c_void_p])
        self._cu_stream_create = bind(
            "cuStreamCreate", [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint]
        )
        self._cu_stream_sync = bind("cuStreamSynchronize", [ctypes.c_void_p])
        self._cu_mem_alloc = bind("cuMemAlloc", [ctypes.POINTER(ctypes.c_ulonglong), ctypes.c_size_t])
        self._cu_mem_free = bind("cuMemFree", [ctypes.c_ulonglong])
        self._cu_htod = bind("cuMemcpyHtoD", [ctypes.c_ulonglong, ctypes.c_void_p, ctypes.c_size_t])
        self._cu_dtoh = bind("cuMemcpyDtoH", [ctypes.c_void_p, ctypes.c_ulonglong, ctypes.c_size_t])

        self._check(self._cu_init(0))
        device = ctypes.c_int()
        self._check(self._cu_device_get(ctypes.byref(device), device_id))
        ctx = ctypes.c_void_p()
        self._check(self._cu_ctx_retain(ctypes.byref(ctx), device))
        self._check(self._cu_ctx_set(ctx))
        self._stream = ctypes.c_void_p()
        self._check(self._cu_stream_create(ctypes.byref(self._stream), 0))

    @staticmethod
    def _check(result: int) -> None:
        if result != 0:
            raise RuntimeError(f"CUDA driver API error {result}")

    @property
    def stream(self) -> int:
        return self._stream.value

    def synchronize(self) -> None:
        self._check(self._cu_stream_sync(self._stream))

    def malloc(self, nbytes: int) -> int:
        ptr = ctypes.c_ulonglong()
        self._check(self._cu_mem_alloc(ctypes.byref(ptr), nbytes))
        return ptr.value

    def free(self, ptr: int) -> None:
        self._check(self._cu_mem_free(ptr))

    def write(self, dst: int, host_array: np.ndarray) -> None:
        arr = np.ascontiguousarray(host_array)
        self._check(self._cu_htod(dst, arr.ctypes.data_as(ctypes.c_void_p), arr.nbytes))

    def read(self, src: int, host_array: np.ndarray) -> None:
        self._check(
            self._cu_dtoh(host_array.ctypes.data_as(ctypes.c_void_p), src, host_array.nbytes)
        )


class YoloDetector(Detector):
    """YOLO (v8/v11 family) on a TensorRT engine, COCO-pretrained.

    Keeps only the requested classes (default: person, cell phone, backpack),
    so the output matches the object classes in shared/message_schema.md.
    """

    def __init__(
        self,
        engine_path: str = DEFAULT_ENGINE,
        classes: list[str] | None = None,
        conf_threshold: float = 0.25,
        iou_threshold: float = 0.45,
        input_size: int = 640,
        device_id: int = 0,
    ):
        if not os.path.exists(engine_path):
            raise FileNotFoundError(
                f"No TensorRT engine at {engine_path}.\n"
                "Build one with:  jetson/build_engine.sh   (downloads the pretrained\n"
                "model, exports ONNX and compiles the engine with trtexec)"
            )
        # Keep the caller's list object so runtime toggling (ClassControl) is
        # visible here without rebuilding the detector.
        self.classes = classes if classes is not None else list(DEFAULT_CLASSES)
        self.conf_threshold = conf_threshold
        self.iou_threshold = iou_threshold
        self.input_size = input_size
        self._coco_names = _load_coco_names()

        self._cuda = _CudaDriver(device_id)
        runtime = trt.Runtime(trt.Logger(trt.Logger.WARNING))
        with open(engine_path, "rb") as f:
            self._engine = runtime.deserialize_cuda_engine(f.read())
        if self._engine is None:
            raise RuntimeError(f"Could not deserialize engine {engine_path}")
        self._context = self._engine.create_execution_context()

        input_names, output_names = [], []
        for i in range(self._engine.num_io_tensors):
            name = self._engine.get_tensor_name(i)
            if self._engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                input_names.append(name)
            else:
                output_names.append(name)
        if len(input_names) != 1 or len(output_names) != 1:
            raise RuntimeError(
                f"Expected 1 input and 1 output tensor, got {len(input_names)}/{len(output_names)}"
            )
        self._in_name, self._out_name = input_names[0], output_names[0]

        self._context.set_input_shape(self._in_name, (1, 3, input_size, input_size))
        out_shape = tuple(self._context.get_tensor_shape(self._out_name))
        if -1 in out_shape:
            raise RuntimeError(
                "Engine has dynamic shapes; rebuild it with a static imgsz "
                "(build_engine.sh exports at a fixed size)"
            )

        self._in_host = np.zeros((1, 3, input_size, input_size), dtype=np.float32)
        self._out_host = np.zeros(out_shape, dtype=np.float32)
        self._in_dev = self._cuda.malloc(self._in_host.nbytes)
        self._out_dev = self._cuda.malloc(self._out_host.nbytes)
        self._context.set_tensor_address(self._in_name, self._in_dev)
        self._context.set_tensor_address(self._out_name, self._out_dev)

    def detect(self, frame: np.ndarray) -> list[Detection]:
        h, w = frame.shape[:2]
        canvas, scale, dx, dy = _letterbox(frame, self.input_size)
        # BGR -> RGB, HWC -> CHW, float32 in 0..1
        blob = np.ascontiguousarray(canvas[:, :, ::-1].transpose(2, 0, 1), dtype=np.float32) / 255.0
        self._cuda.write(self._in_dev, blob)
        self._context.execute_async_v3(self._cuda.stream)
        self._cuda.synchronize()
        self._cuda.read(self._out_dev, self._out_host)

        pred = self._out_host.reshape(-1, self._out_host.shape[-1])
        if pred.shape[0] < pred.shape[1]:
            pred = pred.T  # now (boxes, 4 + num_classes)
        boxes_xywh = pred[:, :4]
        scores = pred[:, 4:]
        if scores.shape[1] == 0:
            return []

        best_ids = scores.argmax(axis=1)
        best_scores = scores.max(axis=1)
        keep = np.nonzero(best_scores >= self.conf_threshold)[0]
        if keep.size == 0:
            return []

        # Everything below is indexed by position in the compressed arrays,
        # which all line up with `keep`.
        kept_ids = best_ids[keep]
        kept_scores = best_scores[keep]
        cx, cy, bw, bh = boxes_xywh[keep].T
        # Undo the letterbox and clip to the frame.
        x1 = np.clip((cx - bw / 2 - dx) / scale, 0, w)
        y1 = np.clip((cy - bh / 2 - dy) / scale, 0, h)
        x2 = np.clip((cx + bw / 2 - dx) / scale, 0, w)
        y2 = np.clip((cy + bh / 2 - dy) / scale, 0, h)

        detections: list[Detection] = []
        for cls_id in np.unique(kept_ids):
            name = self._coco_names.get(int(cls_id))
            if name is None or name not in self.classes:
                continue
            sel = np.nonzero(kept_ids == cls_id)[0]
            nms_boxes = [
                [float(x1[p]), float(y1[p]), float(x2[p] - x1[p]), float(y2[p] - y1[p])]
                for p in sel
            ]
            nms_scores = [float(kept_scores[p]) for p in sel]
            nms_idx = cv2.dnn.NMSBoxes(nms_boxes, nms_scores, self.conf_threshold, self.iou_threshold)
            if nms_idx is None or len(nms_idx) == 0:
                continue
            for j in np.asarray(nms_idx).reshape(-1):
                p = sel[j]
                detections.append(
                    Detection(
                        name,
                        float(kept_scores[p]),
                        (float(x1[p]), float(y1[p]), float(x2[p]), float(y2[p])),
                    )
                )
        detections.sort(key=lambda d: d.confidence, reverse=True)
        return detections

    def close(self) -> None:
        self._cuda.free(self._in_dev)
        self._cuda.free(self._out_dev)