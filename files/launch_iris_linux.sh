#!/usr/bin/env bash
set -uo pipefail
umask 077
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/mb-iris"
mkdir -p "$STATE"
LOG="$STATE/launcher.log"
exec >>"$LOG" 2>&1
dialog() {
  if command -v zenity >/dev/null; then zenity "$@" --title="IRIS Robot Control Center" --width=440
  elif command -v kdialog >/dev/null; then
    if [[ "$1" == "--question" ]]; then kdialog --title IRIS --yesno "${2#--text=}"
    else kdialog --title IRIS --error "${2#--text=}"; fi
  else return 1
  fi
}
URL=http://127.0.0.1:8765
if ! command -v zenity >/dev/null && ! command -v kdialog >/dev/null; then
  echo "Install zenity for graphical startup confirmation."
  exit 1
fi
dialog --question --text="Keep external servo power OFF during startup. Start IRIS?" || exit 0
if ! curl -fsS --max-time 1 "$URL/commission/status" >/dev/null; then
  IRIS_GUI_MODE=1 bash files/start_iris.sh --web </dev/null &
  SERVER=$!
  ready=0
  for n in {1..30}; do
    if curl -fsS --max-time 1 "$URL/commission/status" >/dev/null; then ready=1; break; fi
    kill -0 "$SERVER" 2>/dev/null || break
    sleep 1
  done
  if (( ! ready )); then
    kill "$SERVER" 2>/dev/null || true
    dialog --error --text="IRIS could not start. See $LOG"
    exit 1
  fi
fi
# Dedicated Chromium profile gives the dashboard an app window without browser tabs.
for browser in chromium chromium-browser google-chrome google-chrome-stable microsoft-edge; do
  if command -v "$browser" >/dev/null; then
    "$browser" --app="$URL/" --class=mb-iris --user-data-dir="$STATE/browser" --no-first-run
    exit $?
  fi
done
# Firefox/default-browser fallback still provides a graphical dashboard, no terminal.
xdg-open "$URL/" || dialog --error --text="Unable to open the dashboard. Open $URL manually."
