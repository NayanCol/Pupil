#!/usr/bin/env bash
set -euo pipefail
exec >/home/parag/Pupil/kiosk.log 2>&1
echo "[$(date)] launcher starting"

# Minimal WM so Tk/OpenCV behave correctly
command -v openbox-session >/dev/null 2>&1 && openbox-session &

# Stop screen blanking (ignore timing errors)
xset s off || true
xset -dpms || true
xset s noblank || true

echo "[$(date)] launching python app…"
/usr/bin/python3 /home/parag/Pupil/uirefresh.py
echo "[$(date)] python exited with code $?"
