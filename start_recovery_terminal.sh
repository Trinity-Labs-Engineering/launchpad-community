#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ENTRYPOINT="$ROOT_DIR/recovery/recovery_terminal.py"
WAIT_FOR_PID=""
RECOVERY_MARKER="${XDG_RUNTIME_DIR:-/tmp}/artemis-native-recovery-active"
CHECK_ONLY=0

if [[ "${1:-}" == "--check" ]]; then
  CHECK_ONLY=1
elif [[ "${1:-}" == "--wait-for-pid" ]]; then
  WAIT_FOR_PID="${2:-}"
  [[ "$WAIT_FOR_PID" =~ ^[1-9][0-9]*$ ]] || {
    printf 'Invalid Launchpad process ID: %s\n' "$WAIT_FOR_PID" >&2
    exit 2
  }
elif [[ $# -gt 0 ]]; then
  printf 'Usage: %s [--check | --wait-for-pid PID]\n' "$0" >&2
  exit 2
fi

if [[ -z "${WAYLAND_DISPLAY:-}" ]]; then
  printf 'Artemis recovery terminal requires an active Wayland compositor.\n' >&2
  exit 1
fi

check_terminal() {
  if ! command -v wtype >/dev/null 2>&1; then
    printf 'Artemis recovery terminal requires wtype. Run Launchpad init to install native recovery dependencies.\n' >&2
    exit 1
  fi

  if [[ ! -f "$ENTRYPOINT" ]]; then
    printf 'Artemis native recovery entrypoint is missing: %s\n' "$ENTRYPOINT" >&2
    exit 1
  fi

  if ! /usr/bin/python3 - <<'PY'
import gi
for namespace, version in (("Gtk", "3.0"), ("GtkLayerShell", "0.1"), ("Vte", "2.91")):
    gi.require_version(namespace, version)
from gi.repository import Gtk, GtkLayerShell, Vte
assert Gtk and GtkLayerShell and Vte
PY
  then
    printf 'Artemis recovery terminal requires python3-gi, GTK 3, VTE, and gtk-layer-shell. Run Launchpad init to install native recovery dependencies.\n' >&2
    exit 1
  fi
}

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  check_terminal
  exit 0
fi

mkdir -p "$(dirname "$RECOVERY_MARKER")"
printf '%s\n' "$$" > "$RECOVERY_MARKER"
cleanup_marker() {
  if [[ "$(cat "$RECOVERY_MARKER" 2>/dev/null || true)" == "$$" ]]; then
    rm -f -- "$RECOVERY_MARKER"
  fi
}
trap cleanup_marker EXIT INT TERM

if [[ -n "$WAIT_FOR_PID" ]]; then
  attempts=0
  while kill -0 "$WAIT_FOR_PID" 2>/dev/null && [[ "$attempts" -lt 100 ]]; do
    /usr/bin/sleep 0.05
    attempts=$((attempts + 1))
  done
fi

# Explicit debug handoffs go straight to VTE. Kiosk failures first get an
# independent graphical repair path, even if the terminal cannot load.
if [[ -z "$WAIT_FOR_PID" ]]; then
  if /usr/bin/python3 "$ROOT_DIR/recovery/panel.py"; then
    exit 0
  else
    result=$?
    if [[ $result != 10 ]]; then
      printf 'Recovery panel unavailable (%s). Opening the terminal.\n' "$result" >&2
    fi
  fi
fi
check_terminal
/usr/bin/python3 "$ENTRYPOINT"
