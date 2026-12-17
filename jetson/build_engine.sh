#!/usr/bin/env bash
# Build the YOLO TensorRT engine used by jetson/detector.py.
#
# Steps: download the pretrained YOLO (COCO) -> export ONNX -> compile an
# FP16 engine with trtexec -> write models/coco_names.json (class id -> name).
#
# Usage:
#   jetson/build_engine.sh            # build if the engine is missing
#   jetson/build_engine.sh --force    # rebuild even if the engine exists
#   MODEL=yolov8n jetson/build_engine.sh
set -euo pipefail

cd "$(dirname "$0")"
MODEL="${MODEL:-yolo11s}"
INPUT_SIZE="${INPUT_SIZE:-640}"
VENV="${VENV:-/tmp/ai-guard-export-venv}"

mkdir -p models
ENGINE="models/${MODEL}_fp16.engine"
ONNX="models/${MODEL}.onnx"

if [[ -f "$ENGINE" && "${1:-}" != "--force" ]]; then
    echo "Engine already exists: $ENGINE (use --force to rebuild)"
    exit 0
fi

# --- export venv (torch + ultralytics; CPU is fine for exporting) ----------
if [[ ! -x "$VENV/bin/python" ]]; then
    echo "== creating export venv at $VENV =="
    python3 -m venv --without-pip --system-site-packages "$VENV" \
        || python3 -m venv "$VENV"
fi
if [[ ! -x "$VENV/bin/pip" ]]; then
    echo "== bootstrapping pip (no ensurepip on this system) =="
    curl -sL https://bootstrap.pypa.io/get-pip.py -o /tmp/get-pip.py
    "$VENV/bin/python" /tmp/get-pip.py --quiet
fi
if ! "$VENV/bin/python" -c "import ultralytics" 2>/dev/null; then
    echo "== installing ultralytics (downloads torch, be patient) =="
    "$VENV/bin/python" -m pip install --quiet ultralytics
fi

# --- ONNX export + class id verification ------------------------------------
echo "== exporting $MODEL to ONNX (imgsz=$INPUT_SIZE) =="
cd models
"$VENV/bin/python" - "$MODEL" "$INPUT_SIZE" <<'PY'
import json
import sys

from ultralytics import YOLO

model_name, imgsz = sys.argv[1], int(sys.argv[2])
model = YOLO(f"{model_name}.pt")  # downloads the weights on first use
names = model.names               # {class id: name}

# The placeholder classes in shared/message_schema.md must exist in COCO.
target_ids = {}
for wanted in ("person", "cell phone", "backpack"):
    found = [cid for cid, name in names.items() if name == wanted]
    assert found, f"{wanted!r} missing from the COCO class list"
    target_ids[wanted] = found[0]
print("target class ids:", target_ids)

with open("coco_names.json", "w") as f:
    json.dump({str(cid): name for cid, name in names.items()}, f, indent=1)

model.export(format="onnx", imgsz=imgsz)
PY
cd ..

# --- TensorRT engine ---------------------------------------------------------
echo "== compiling FP16 engine with trtexec (takes a few minutes) =="
/usr/src/tensorrt/bin/trtexec --onnx="$ONNX" --saveEngine="$ENGINE" --fp16

echo
echo "Done: $ENGINE"
echo "Try it:  .venv/bin/python jetson/main.py --video <file> --dry-run --no-view"