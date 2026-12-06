#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "================================================================"
echo "  ZOOM RADAR STUDIO - LAUNCHER (macOS / Linux)"
echo "================================================================"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] Python 3.10+ is required."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "[SETUP] Creating virtual environment (.venv)..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip >/dev/null
  .venv/bin/python -m pip install -r requirements.txt
  echo "[NOTE] For system speaker audio capture on macOS:"
  echo "       brew install portaudio blackhole-2ch && .venv/bin/pip install pyaudio"
fi

PORT="${ZOOM_RADAR_PORT:-8765}"
if [ -f ".env" ]; then
  ENV_PORT=$(grep -E '^ZOOM_RADAR_PORT=' .env | tail -n 1 | cut -d'=' -f2 | tr -d '[:space:]' || true)
  if [ -n "$ENV_PORT" ]; then
    PORT="$ENV_PORT"
  fi
fi

URL="http://127.0.0.1:${PORT}"
echo "[OK] Starting Bs Hieu Oncology Meeting Assistant at ${URL} ..."

.venv/bin/python server.py &
SERVER_PID=$!
sleep 2

if command -v open >/dev/null 2>&1; then
  open "$URL"
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$URL"
fi

echo "[INFO] Press Ctrl+C to stop the server."
wait $SERVER_PID
