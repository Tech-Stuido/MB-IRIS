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
  else python3 - "$@" <<'PY'
import sys
import tkinter as tk
from tkinter import messagebox
root=tk.Tk();root.withdraw()
try:
    msg=sys.argv[2].removeprefix("--text=")
    if sys.argv[1]=="--question": sys.exit(0 if messagebox.askokcancel("IRIS Robot Control Center",msg) else 1)
    messagebox.showerror("IRIS Robot Control Center",msg)
finally: root.destroy()
PY
  fi
}
URL=http://127.0.0.1:8765
dialog --question --text="Keep external servo power OFF during startup. Start IRIS?" || exit 0
probe() { python3 -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8765/",timeout=2).close()' 2>/dev/null; }
if ! probe; then
  IRIS_GUI_MODE=1 bash files/start_iris.sh --web </dev/null &
  SERVER=$!
  ready=0
  for n in {1..30}; do
    if probe; then ready=1; break; fi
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
    if "$browser" --app="$URL/" --class=mb-iris --user-data-dir="$STATE/browser" --no-first-run; then exit 0; fi
    echo "App-mode browser failed; trying fallback."
  fi
done
# Firefox/default-browser fallback still provides a graphical dashboard, no terminal.
xdg-open "$URL/" || dialog --error --text="Unable to open the dashboard. Open $URL manually."
