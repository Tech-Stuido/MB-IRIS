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
web_mode=false
case "${1:-}" in
    --web)
        web_mode=true
        mode=(--move)
        shift
        ;;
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
        echo "Usage: bash files/start_iris.sh [--reset-key] [--web|--move|--vision-only] [--camera N]" >&2
        exit 2
    fi
fi
PYTHON=python3
if [[ -x "$ROOT/.venv/bin/python" ]]; then PYTHON="$ROOT/.venv/bin/python"; fi
if ! "$PYTHON" -c 'import cv2' >/dev/null 2>&1; then
    echo "OpenCV missing. Install with: sudo apt install python3-opencv" >&2
    exit 1
fi
# Own only the SSH connection we create; never kill an existing tunnel.
CONTROL_DIR=""
cleanup() {
    if [[ -n "$CONTROL_DIR" ]]; then
        ssh -S "$CONTROL_DIR/socket" -O exit "$PI_TARGET" >/dev/null 2>&1 || true
        rm -rf -- "$CONTROL_DIR"
    fi
}
trap cleanup EXIT
PI_TARGET="${IRIS_PI_SSH:-genos@192.168.1.196}"
if (( ${#mode[@]} )); then
    if ! python3 - <<'PY'
import socket
try:
    with socket.create_connection(("127.0.0.1",8766),timeout=2):
        pass
except OSError:
    raise SystemExit(1)
PY
    then
        echo "Opening SSH tunnel to $PI_TARGET (Pi password may be required)."
        CONTROL_DIR="$(mktemp -d /tmp/iris-ssh.XXXXXXXX)"
        if ! ssh -fN -M -S "$CONTROL_DIR/socket" -o ExitOnForwardFailure=yes \
            -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
            -o ConnectTimeout=10 -L 127.0.0.1:8766:127.0.0.1:8766 "$PI_TARGET"; then
            if ! $web_mode; then exit 1; fi
            echo "SSH unavailable; starting website in vision-only mode."
        fi
    fi
    echo "Checking Raspberry Pi controller..."
    # Read-only preflight; does not command physical movement.
    if ! python3 - <<'PY'
import json, socket
try:
    with socket.create_connection(("127.0.0.1",8766),timeout=3) as s:
        s.sendall(b'{"command":"PING"}\n')
        with s.makefile("rb") as f:
            status=json.loads(f.readline(4097))
    print("Controller status:", json.dumps(status, indent=2))
    if not (status.get("status")=="ok" and status.get("hardware_enabled") is True
            and status.get("calibration_mode") is True and status.get("stop_latched") is False
            and status.get("coordinated_motion_enabled") is False
            and status.get("calibration_channel") in (0,1,2)):
        raise RuntimeError("Controller is not ready for CH0–CH2 calibration.")
    print("Connected to Pi controller; active channel:",status["calibration_channel"])
except Exception as e:
    raise SystemExit("Controller preflight failed: "+str(e)+
        "\nThe tunnel may be open but the Pi controller is unavailable or locked. Keep servo power off and check the controller on the Pi.")
PY
    then
        if ! $web_mode; then exit 1; fi
        echo "Movement locked; starting website anyway. Camera AI is available independently."
    fi
fi
cd "$ROOT"
if $web_mode; then
    export IRIS_TRANSPORT=ssh IRIS_ALLOW_AUTONOMOUS_MOTION=0 IRIS_ALLOW_PRESET_MOTIONS=0
    echo "Open http://127.0.0.1:8765 in your Dell browser."
    "$PYTHON" files/iris_bridge.py
else
    "$PYTHON" files/iris_vision_commissioning.py "${mode[@]}" "$@"
fi
