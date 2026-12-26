#!/bin/sh
# =============================================================================
# Tanmay Tube v2 startup
#   1. Start the bgutil PO-token provider on 127.0.0.1:4416 (background).
#      It is only reachable inside this container — never exposed publicly.
#   2. Wait until it answers /ping (max ~30 seconds).
#   3. Start the Tanmay Tube web server with gunicorn (foreground).
# If the provider fails to start, the site still runs — YouTube may then
# bot-check some requests, and /health will honestly report pot up=false.
# =============================================================================
set -u

echo "[tanmay-tube] starting PO-token provider on 127.0.0.1:4416 ..."
node /opt/bgutil-pot/build/main.js --host 127.0.0.1 --port 4416 &
POT_PID=$!

# Wait for the provider to answer (python is always available here).
python3 - <<'PYEOF'
import time, urllib.request
for attempt in range(30):
    try:
        with urllib.request.urlopen("http://127.0.0.1:4416/ping", timeout=2) as r:
            print("[tanmay-tube] PO-token provider is up:", r.read().decode()[:120])
            break
    except Exception:
        time.sleep(1)
else:
    print("[tanmay-tube] WARNING: PO-token provider did not answer in 30s; continuing anyway")
PYEOF

echo "[tanmay-tube] starting web server on port ${PORT:-8000} ..."
exec gunicorn app:app \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers 2 \
    --threads 8 \
    --timeout 0 \
    --access-logfile - \
    --error-logfile -
