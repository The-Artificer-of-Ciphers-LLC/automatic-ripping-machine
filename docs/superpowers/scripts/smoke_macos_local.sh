#!/usr/bin/env bash
set -euo pipefail

# Fork-local macOS live-process smoke check (run outside tool sandbox).
# Exercises:
#   1) pytest test/integration
#   2) `arm init --non-interactive` in a temporary workspace
#   3) live `arm watch --with-web` process -> curl /, /settings, /json?mode=joblist
#   4) clean SIGINT shutdown with zero tracebacks in stderr

REPO_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
VENV_PY="$REPO_ROOT/.venv/bin/python"
ARM_BIN="$REPO_ROOT/.venv/bin/arm"

if [[ ! -x "$ARM_BIN" ]]; then
  echo "ERROR: $ARM_BIN not found. Run: uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e \".[macos,web,dev]\"" >&2
  exit 1
fi

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/arm-macos-smoke.XXXXXX")"
WATCH_PID=""

cleanup() {
  if [[ -n "$WATCH_PID" ]] && kill -0 "$WATCH_PID" 2>/dev/null; then
    kill -INT "$WATCH_PID" 2>/dev/null || true
    wait "$WATCH_PID" 2>/dev/null || true
  fi
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

export ARM_CONFIG_FILE="$TMP_DIR/config/arm.yaml"

echo "[1/4] Running unmocked integration tests..."
"$VENV_PY" -m pytest "$REPO_ROOT/test/integration" -v

echo "[2/4] Initializing temporary ARM instance..."
"$ARM_BIN" init --non-interactive --media-dir "$TMP_DIR/media"
"$ARM_BIN" config set WEBSERVER_PORT 18088
"$ARM_BIN" config set DISABLE_LOGIN true

echo "[3/4] Starting live 'arm watch --with-web' on 127.0.0.1:18088..."
"$ARM_BIN" watch --with-web >"$TMP_DIR/watch.stdout" 2>"$TMP_DIR/watch.stderr" &
WATCH_PID=$!

for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:18088/json?mode=joblist" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

for route in "/" "/settings" "/json?mode=joblist"; do
  code="$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:18088${route}")"
  if [[ "$code" != "200" ]]; then
    echo "ERROR: GET ${route} returned HTTP $code" >&2
    cat "$TMP_DIR/watch.stderr" >&2
    exit 1
  fi
  echo "  GET ${route} -> HTTP ${code}"
done

echo "[4/4] Stopping 'arm watch --with-web' via SIGINT..."
kill -INT "$WATCH_PID"
wait "$WATCH_PID" || true
WATCH_PID=""

if grep -q "Traceback" "$TMP_DIR/watch.stderr"; then
  echo "ERROR: Traceback found in watch stderr:" >&2
  cat "$TMP_DIR/watch.stderr" >&2
  exit 1
fi

echo "OK: macOS live-process smoke check passed."
