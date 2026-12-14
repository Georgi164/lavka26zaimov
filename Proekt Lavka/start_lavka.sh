#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
fi

.venv/bin/python app.py &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT
sleep 2

if command -v open >/dev/null 2>&1; then
  open http://127.0.0.1:5000
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open http://127.0.0.1:5000
else
  echo "Отвори http://127.0.0.1:5000 в браузъра си."
fi

wait "$SERVER_PID"
