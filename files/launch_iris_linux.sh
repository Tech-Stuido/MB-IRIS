#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
echo "IRIS Robot Control Center"
echo "Keep external servo power OFF during startup."
read -r -p "Press Enter when ready (Ctrl+C cancels). "
bash files/start_iris.sh --web
rc=$?
if (( rc != 0 )); then
  echo "IRIS stopped with error $rc."
  read -r -p "Press Enter to close."
fi
exit "$rc"
