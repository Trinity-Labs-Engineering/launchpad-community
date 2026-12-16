#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
APP_FILE="$ROOT_DIR/main.py"

# Stop only Launchpad's own server.  Killing Chromium alone leaves the Python
# listener alive on port 8764, causing every following Launchpad boot to fail.
launchpad_pids=()
while IFS= read -r pid; do
  while IFS= read -r argument; do
    if [[ "$(basename "$argument")" == "main.py" ]] && [[ "$(readlink -f "$argument" 2>/dev/null || true)" == "$APP_FILE" ]]; then
      launchpad_pids+=("$pid")
      break
    fi
  done < <(tr '\0' '\n' < "/proc/$pid/cmdline" 2>/dev/null || true)
done < <(pgrep -f 'python.*main\.py' || true)

if (( ${#launchpad_pids[@]} == 0 )); then
  exit 0
fi

kill -TERM "${launchpad_pids[@]}" 2>/dev/null || true

for _ in {1..30}; do
  remaining=()
  for pid in "${launchpad_pids[@]}"; do
    if kill -0 "$pid" 2>/dev/null; then
      remaining+=("$pid")
    fi
  done
  if (( ${#remaining[@]} == 0 )); then
    exit 0
  fi
  sleep 0.1
done

# The normal SIGTERM path asks Launchpad to close its browser.  Escalate only
# the exact process if it did not exit in time.
kill -KILL "${remaining[@]}" 2>/dev/null || true
