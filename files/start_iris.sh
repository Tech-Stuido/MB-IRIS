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
if [[ ! -s "$KEYFILE" && "${IRIS_GUI_MODE:-0}" == 1 && -z "${GEMINI_API_KEY:-}" ]]; then
    export GEMINI_API_KEY=""
else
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
fi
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
# One managed SSH connection for remote startup and forwarding.
CONTROL_DIR=""
WATCH_PID=""
BRIDGE_PID=""
PI_TARGET="${IRIS_PI_SSH:-genos@192.168.1.196}"
cleanup() {
    if [[ -n "$BRIDGE_PID" ]]; then
        kill "$BRIDGE_PID" 2>/dev/null || true
        wait "$BRIDGE_PID" 2>/dev/null || true
    fi
    if [[ -n "$WATCH_PID" ]]; then
        kill "$WATCH_PID" 2>/dev/null || true
        wait "$WATCH_PID" 2>/dev/null || true
    fi
    if [[ -n "$CONTROL_DIR" ]]; then
        ssh -S "$CONTROL_DIR/socket" -O exit "$PI_TARGET" >/dev/null 2>&1 || true
        rm -rf -- "$CONTROL_DIR"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if $web_mode; then
    export IRIS_TRANSPORT=ssh IRIS_ALLOW_AUTONOMOUS_MOTION=0 IRIS_ALLOW_PRESET_MOTIONS=0
    if "$PYTHON" -c 'import socket; s=socket.create_connection(("127.0.0.1",8765),1); s.close()' 2>/dev/null; then
        echo "Port 8765 already in use. Close the earlier IRIS instance." >&2
        exit 1
    fi
    "$PYTHON" -u "$ROOT/files/iris_bridge.py" &
    BRIDGE_PID=$!
    echo "Dashboard starting at http://127.0.0.1:8765; Pi connection proceeds separately."
    if [[ "${IRIS_GUI_MODE:-0}" != 1 ]]; then
    ( for n in {1..30}; do
        if "$PYTHON" -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8765/",timeout=1).close()' 2>/dev/null; then
            "$PYTHON" -m webbrowser -t http://127.0.0.1:8765 >/dev/null 2>&1 || true
            break
        fi
        sleep 1
    done ) &
    fi
fi
if (( ${#mode[@]} )); then
    echo "Connecting to Raspberry Pi (password may be required once)."
    CONTROL_DIR="$(mktemp -d /tmp/iris-ssh.XXXXXXXX)"
    # Reuse an existing local forward if present, without terminating it.
    FORWARD=()
    if ! "$PYTHON" -c 'import socket; s=socket.create_connection(("127.0.0.1",8766),2); s.close()' 2>/dev/null; then
        FORWARD=(-L 127.0.0.1:8766:127.0.0.1:8766)
    fi
    if ssh -fN -M -S "$CONTROL_DIR/socket" -o BatchMode=yes -o ExitOnForwardFailure=yes \
        -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -o ConnectTimeout=10 \
        "${FORWARD[@]}" "$PI_TARGET"; then
        echo "Checking Pi controller. Keep external servo power OFF during startup."
        if ! ssh -S "$CONTROL_DIR/socket" "$PI_TARGET" 'bash -s' <<'REMOTE'
set -eu
cd "$HOME/MB-IRIS"
if ss -H -ltn "sport = :8766" | grep -q .; then
    echo "Existing Pi controller retained; no automatic STOP reset."
    exit 0
fi
if [ ! -f pi/iris_pca9685_server.py ]; then
    echo "Pi controller source missing." >&2
    exit 1
fi
if [ ! -x .venv/bin/python ]; then
    echo "Pi virtual environment missing." >&2
    exit 1
fi
mkdir -p "$HOME/.local/state/mb-iris"
# Start only when port is unused. No automatic servo movement or STOP reset.
nohup env IRIS_ENABLE_HARDWARE=1 IRIS_CALIBRATION_MODE=0 IRIS_CALIBRATION_CHANNEL=0 IRIS_GRIPPER_ONLY=1 IRIS_ALLOW_COORDINATED_MOTION=0 \
    .venv/bin/python pi/iris_pca9685_server.py >"$HOME/.local/state/mb-iris/controller.log" 2>&1 </dev/null &
for n in 1 2 3 4 5; do
    sleep 1
    if ss -H -ltn "sport = :8766" | grep -q .; then
        echo "Pi controller started."
        exit 0
    fi
done
tail -n 15 "$HOME/.local/state/mb-iris/controller.log"
exit 1
REMOTE
        then
            echo "Pi startup failed; see output above."
            if ! $web_mode; then exit 1; fi
        fi
    else
        echo "SSH unavailable."
        if ! $web_mode; then exit 1; fi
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
    if [[ -n "$CONTROL_DIR" ]] && (( ${#FORWARD[@]} > 0 )); then
        # Reconnect the owned SSH tunnel only, never restart the controller or replay motion.
        (
            while sleep 5; do
                if ! ssh -S "$CONTROL_DIR/socket" -O check "$PI_TARGET" >/dev/null 2>&1; then
                    echo "SSH tunnel lost; attempting key-based reconnect." >&2
                    ssh -fN -M -S "$CONTROL_DIR/socket" -o BatchMode=yes \
                        -o ExitOnForwardFailure=yes -o ServerAliveInterval=10 \
                        -o ServerAliveCountMax=3 -o ConnectTimeout=5 \
                        -L 127.0.0.1:8766:127.0.0.1:8766 "$PI_TARGET" </dev/null || true
                fi
            done
        ) &
        WATCH_PID=$!
    fi
    export IRIS_TRANSPORT=ssh IRIS_ALLOW_AUTONOMOUS_MOTION=0 IRIS_ALLOW_PRESET_MOTIONS=0
    echo "IRIS dashboard: http://127.0.0.1:8765"
    wait "$BRIDGE_PID"
else
    "$PYTHON" files/iris_vision_commissioning.py "${mode[@]}" "$@"
fi
