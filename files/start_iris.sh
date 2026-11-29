#!/usr/bin/env bash
# Run on Dell Ubuntu. Key stays outside the Git repository.
set -euo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG="${HOME}/.config/mb-iris"
KEYFILE="$CONFIG/gemini.key"
mkdir -p -- "$CONFIG"
chmod 700 -- "$CONFIG"
if [[ "${1:-}" == "--reset-key" ]]; then
    rm -f -- "$KEYFILE"
    shift
fi
if [[ -L "$KEYFILE" ]]; then
    echo "Refusing a symbolic-link credential file." >&2
    exit 1
fi
if [[ ! -s "$KEYFILE" ]]; then
    key="${GEMINI_API_KEY:-}"
    if [[ -z "$key" ]]; then
        read -rsp "Enter Gemini API key (saved locally for future launches): " key
        echo
    fi
    if [[ -z "$key" || "$key" =~ [[:space:]] ]]; then
        echo "Invalid empty key or whitespace in key." >&2
        exit 1
    fi
    printf '%s\n' "$key" > "$KEYFILE"
    unset key
fi
chmod 600 -- "$KEYFILE"
IFS= read -r GEMINI_API_KEY < "$KEYFILE"
export GEMINI_API_KEY
export IRIS_GEMINI_MODEL="${IRIS_GEMINI_MODEL:-gemini-robotics-er-2-preview}"
mode=()
case "${1:-}" in
    --move)
        mode=(--move)
        shift
        ;;
    --vision-only)
        shift
        ;;
esac
if (( $# > 0 )); then
    if [[ $# -ne 2 || "$1" != "--camera" || ! "$2" =~ ^[0-9]+$ ]]; then
        echo "Usage: bash files/start_iris.sh [--reset-key] [--move|--vision-only] [--camera N]" >&2
        exit 2
    fi
fi
if ! python3 -c 'import cv2' >/dev/null 2>&1; then
    echo "OpenCV missing. Install with: sudo apt install python3-opencv" >&2
    exit 1
fi
if (( ${#mode[@]} )); then
    # Read-only preflight; does not command physical movement.
    python3 - <<'PY'
import json, socket
try:
    with socket.create_connection(("127.0.0.1",8766),timeout=3) as s:
        s.sendall(b'{"command":"PING"}\n')
        with s.makefile("rb") as f:
            status=json.loads(f.readline(4097))
    if not (status.get("status")=="ok" and status.get("hardware_enabled") is True
            and status.get("calibration_mode") is True and status.get("stop_latched") is False
            and status.get("coordinated_motion_enabled") is False
            and status.get("calibration_channel") in (0,1,2)):
        raise RuntimeError("Controller is not ready for CH0–CH2 calibration.")
    print("Connected to Pi controller; active channel:",status["calibration_channel"])
except Exception as e:
    raise SystemExit("Controller preflight failed: "+str(e)+
        "\nKeep servo power off and check the Pi controller and existing SSH tunnel.")
PY
fi
cd "$ROOT"
exec python3 files/iris_vision_commissioning.py "${mode[@]}" "$@"
