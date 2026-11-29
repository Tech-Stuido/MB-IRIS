#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APPDIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPDIR"
# A terminal-backed application allows the existing secure SSH password prompt.
# No passwords are stored in the shortcut.
python3 - "$ROOT" "$APPDIR/mb-iris.desktop" <<'PY'
import sys
from pathlib import Path
root=Path(sys.argv[1])
dest=Path(sys.argv[2])
def quote(s):
    return '"' + str(s).replace('\\','\\\\').replace('"','\\"').replace('$','\\$').replace('`','\\`').replace('%','%%') + '"'
dest.write_text('[Desktop Entry]\nType=Application\nName=IRIS Robot Control Center\nComment=Start AI vision and Raspberry Pi robot control\nExec=bash '+quote(root/'files'/'launch_iris_linux.sh')+'\nIcon=applications-engineering\nTerminal=true\nCategories=Utility;Science;\nStartupNotify=false\n')
dest.chmod(0o755)
print('Installed:',dest)
PY
echo "Search for IRIS Robot Control Center in the Linux applications menu."
