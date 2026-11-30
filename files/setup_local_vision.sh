#!/usr/bin/env bash
# Explicit one-time install of local vision dependencies and model weights.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
PYTHON="$PWD/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  echo "IRIS virtual environment missing: $PYTHON" >&2
  exit 1
fi
"$PYTHON" -m pip install ultralytics
mkdir -p "$HOME/.config/mb-iris"
cd "$HOME/.config/mb-iris"
# Model download occurs only in this explicitly invoked setup script.
"$PYTHON" - <<'PY'
from ultralytics import YOLO
from pathlib import Path
model=YOLO("yolo11n.pt")
if not Path("yolo11n.pt").is_file():
    raise SystemExit("Model weights not found in expected location")
print("IRIS local YOLO model ready.")
PY
