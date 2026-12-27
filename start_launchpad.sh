#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
RECOVERY_MARKER="${XDG_RUNTIME_DIR:-/tmp}/artemis-native-recovery-active"

# The native terminal can be launched directly by a newer Launchpad while an
# older root-owned supervisor is still installed on a development device.
# Hold this React startup until that one-shot recovery process has finished.
if [[ -f "$RECOVERY_MARKER" ]]; then
  recovery_pid="$(cat "$RECOVERY_MARKER" 2>/dev/null || true)"
  if [[ "$recovery_pid" =~ ^[1-9][0-9]*$ ]] && kill -0 "$recovery_pid" 2>/dev/null; then
    printf '[launchpad] Native recovery is active (pid=%s); waiting before React startup.\n' "$recovery_pid" >&2
    while [[ -f "$RECOVERY_MARKER" ]] && kill -0 "$recovery_pid" 2>/dev/null; do
      /usr/bin/sleep 0.2
    done
  elif [[ -f "$RECOVERY_MARKER" ]]; then
    rm -f -- "$RECOVERY_MARKER"
  fi
fi

APP_FILE="$ROOT_DIR/main.py"
BUILD_SCRIPT="$ROOT_DIR/bin/build.sh"
KILL_SCRIPT="$ROOT_DIR/bin/kill.sh"
WEBKIOSK_OSK_BUNDLE="$ROOT_DIR/webkiosk/dismiss_extension/onscreen-keyboard.js"
SHARED_OSK_SOURCE="$ROOT_DIR/../onscreen-keyboard/src"
ASSET_VALIDATOR="$ROOT_DIR/bin/validate_assets.py"

default_artemis_home() {
  if [[ -n "${ARTEMIS_HOME:-}" ]]; then
    printf '%s\n' "$ARTEMIS_HOME"
  elif [[ -n "${HOME:-}" && "$HOME" != "/root" ]]; then
    printf '%s\n' "$HOME"
  elif getent passwd artemis >/dev/null 2>&1; then
    getent passwd artemis | cut -d: -f6
  else
    printf '%s\n' "${HOME:-.}"
  fi
}

export ARTEMIS_HOME="$(default_artemis_home)"
export HOUSTON_DIR="${HOUSTON_DIR:-$ARTEMIS_HOME/houston}"
export ARTEMIS_HOUSTON_ROOT="${ARTEMIS_HOUSTON_ROOT:-/data/artemis/houston}"
export ARTEMIS_USB_TRANSFER_ENABLED="${ARTEMIS_USB_TRANSFER_ENABLED:-1}"
export ARTEMIS_USER_FILES_ROOT="${ARTEMIS_USER_FILES_ROOT:-/data/artemis/user-files}"
export LAUNCHPAD_USER_FILES_ROOT="${LAUNCHPAD_USER_FILES_ROOT:-$ARTEMIS_USER_FILES_ROOT}"
export HOUSTON_DATA_DIR="${HOUSTON_DATA_DIR:-$ARTEMIS_HOUSTON_ROOT/data}"
export HOUSTON_RECORDINGS_DIR="${HOUSTON_RECORDINGS_DIR:-$ARTEMIS_USER_FILES_ROOT/Recordings}"
export LAUNCHPAD_STATE_DIR="${LAUNCHPAD_STATE_DIR:-$HOUSTON_DATA_DIR/launchpad}"
export LAUNCHPAD_APP_LOG_DIR="${LAUNCHPAD_APP_LOG_DIR:-$HOUSTON_DATA_DIR/logs/launchpad}"
export LAUNCHPAD_CHROMIUM_PROFILE_DIR="${LAUNCHPAD_CHROMIUM_PROFILE_DIR:-$LAUNCHPAD_STATE_DIR/chromium-profile}"
export LAUNCHPAD_HOUSTON_DOWNLOADS_DIR="${LAUNCHPAD_HOUSTON_DOWNLOADS_DIR:-$HOUSTON_DATA_DIR/Downloads}"
export LAUNCHPAD_BROWSER_DOWNLOAD_ROOT="${LAUNCHPAD_BROWSER_DOWNLOAD_ROOT:-$ARTEMIS_USER_FILES_ROOT}"
export ARTEMIS_STATE_DIR="${ARTEMIS_STATE_DIR:-$HOUSTON_DATA_DIR/state}"
export ARTEMIS_LABWC_CONFIG_FILE="${ARTEMIS_LABWC_CONFIG_FILE:-$HOUSTON_DATA_DIR/config/labwc/rc.xml}"
export HOUSTON_BACKEND_LOG="${HOUSTON_BACKEND_LOG:-$HOUSTON_DATA_DIR/logs/houston/backend.log}"
export HOUSTON_AUDIO_LOG_DIR="${HOUSTON_AUDIO_LOG_DIR:-$HOUSTON_DATA_DIR/logs/houston/audio}"
export HOUSTON_UART_LOG_DIR="${HOUSTON_UART_LOG_DIR:-$HOUSTON_DATA_DIR/logs/houston}"
export HOUSTON_PLUGIN_LOG_DIR="${HOUSTON_PLUGIN_LOG_DIR:-$HOUSTON_DATA_DIR/logs/houston/plugins}"
export HOUSTON_UI_SERVER_LOG="${HOUSTON_UI_SERVER_LOG:-$HOUSTON_DATA_DIR/logs/houston/ui-http.log}"
export HOUSTON_CHROMIUM_PROFILE_DIR="${HOUSTON_CHROMIUM_PROFILE_DIR:-$HOUSTON_DATA_DIR/houston-chromium-profile}"
export HOUSTON_LOADING_SCREEN_STATUS_FILE="${HOUSTON_LOADING_SCREEN_STATUS_FILE:-$HOUSTON_DATA_DIR/state/houston/loading_screen_status.json}"
export HOUSTON_LOADING_SCREEN_PID_FILE="${HOUSTON_LOADING_SCREEN_PID_FILE:-$HOUSTON_DATA_DIR/run/houston/loading_screen.pid}"

mkdir -p \
  "$HOUSTON_DATA_DIR/NAM" \
  "$HOUSTON_DATA_DIR/IR" \
  "$LAUNCHPAD_HOUSTON_DOWNLOADS_DIR" \
  "$LAUNCHPAD_STATE_DIR" \
  "$LAUNCHPAD_APP_LOG_DIR" \
  "$ARTEMIS_STATE_DIR" \
  "$(dirname "$ARTEMIS_LABWC_CONFIG_FILE")" \
  "$(dirname "$HOUSTON_BACKEND_LOG")" \
  "$HOUSTON_AUDIO_LOG_DIR" \
  "$HOUSTON_UART_LOG_DIR" \
  "$HOUSTON_PLUGIN_LOG_DIR" \
  "$(dirname "$HOUSTON_UI_SERVER_LOG")" \
  "$(dirname "$HOUSTON_LOADING_SCREEN_STATUS_FILE")" \
  "$(dirname "$HOUSTON_LOADING_SCREEN_PID_FILE")"

if [[ "$ARTEMIS_USER_FILES_ROOT" != "/data/artemis/user-files" ]] || mountpoint -q "$ARTEMIS_USER_FILES_ROOT"; then
  mkdir -p \
    "$ARTEMIS_USER_FILES_ROOT/Downloads" \
    "$HOUSTON_RECORDINGS_DIR" \
    "$ARTEMIS_USER_FILES_ROOT/Imports/NAM" \
    "$ARTEMIS_USER_FILES_ROOT/Imports/IR" \
    "$ARTEMIS_USER_FILES_ROOT/Updates"
fi

log() {
  printf '[launchpad] %s\n' "$*" >&2
}

setting_disabled() {
  case "${1:-}" in
    0|false|False|FALSE|no|No|NO|off|Off|OFF)
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

wayland_output() {
  local output="${LAUNCHPAD_WAYLAND_OUTPUT:-${ARTEMIS_WAYLAND_OUTPUT:-}}"

  if [[ -z "$output" ]] && command -v wlr-randr >/dev/null 2>&1; then
    output="$(wlr-randr | awk '/^[^[:space:]]/ { print $1; exit }')"
  fi

  printf '%s\n' "$output"
}

rotate_wayland_display() {
  if [[ -z "${WAYLAND_DISPLAY:-}" ]]; then
    return 0
  fi

  if setting_disabled "${LAUNCHPAD_WAYLAND_ROTATION:-1}"; then
    log "Wayland display rotation disabled"
    return 0
  fi

  if ! command -v wlr-randr >/dev/null 2>&1; then
    log "wlr-randr not found; skipping Wayland display rotation"
    return 0
  fi

  local transform="${LAUNCHPAD_WAYLAND_TRANSFORM:-${ARTEMIS_WAYLAND_TRANSFORM:-}}"
  if [[ -z "$transform" ]]; then
    log "No Wayland display rotation configured; skipping display rotation"
    return 0
  fi

  local output
  output="$(wayland_output)"

  if [[ -z "$output" ]]; then
    log "No Wayland output found; skipping display rotation"
    return 0
  fi

  log "Applying Wayland display rotation: output=$output transform=$transform"
  wlr-randr --output "$output" --transform "$transform"
}

configure_labwc_touch() {
  if [[ -z "${WAYLAND_DISPLAY:-}" ]]; then
    return 0
  fi

  local touch_map="${LAUNCHPAD_LABWC_TOUCH_MAP:-${ARTEMIS_LABWC_TOUCH_MAP:-}}"
  if [[ -z "$touch_map" ]]; then
    log "No labwc touch mapping configured; skipping labwc touch mapping"
    return 0
  fi

  if setting_disabled "$touch_map"; then
    log "labwc touch mapping disabled"
    return 0
  fi

  if ! command -v wlr-randr >/dev/null 2>&1; then
    log "wlr-randr not found; skipping labwc touch mapping"
    return 0
  fi

  local output
  output="$(wayland_output)"

  if [[ -z "$output" ]]; then
    log "No Wayland output found; skipping labwc touch mapping"
    return 0
  fi

  local config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
  local rc_file="${LAUNCHPAD_LABWC_CONFIG_FILE:-${ARTEMIS_LABWC_CONFIG_FILE:-$config_home/labwc/rc.xml}}"
  local rc_dir
  rc_dir="$(dirname "$rc_file")"
  local mouse_emulation="${LAUNCHPAD_LABWC_TOUCH_MOUSE_EMULATION:-${ARTEMIS_LABWC_TOUCH_MOUSE_EMULATION:-no}}"
  if setting_disabled "$mouse_emulation"; then
    mouse_emulation="no"
  else
    mouse_emulation="yes"
  fi
  local touch_line="  <touch mapToOutput=\"$output\" mouseEmulation=\"$mouse_emulation\" />"

  mkdir -p "$rc_dir"

  if [[ ! -s "$rc_file" ]]; then
    cat > "$rc_file" <<EOF
<?xml version="1.0"?>
<labwc_config>
$touch_line
</labwc_config>
EOF
  else
    local tmp
    tmp="$(mktemp "$rc_file.XXXXXX")"

    if grep -Eq '^[[:space:]]*<touch([[:space:]][^>]*)?/?>' "$rc_file"; then
      awk -v replacement="$touch_line" '
        /^[[:space:]]*<touch([[:space:]][^>]*)?\/?>/ && !done {
          print replacement
          done = 1
          next
        }
        { print }
      ' "$rc_file" > "$tmp"
    elif grep -q '</labwc_config>' "$rc_file"; then
      awk -v replacement="$touch_line" '
        /<\/labwc_config>/ && !done {
          print replacement
          done = 1
        }
        { print }
      ' "$rc_file" > "$tmp"
    else
      rm -f "$tmp"
      log "labwc config has no labwc_config root; skipping touch mapping: $rc_file"
      return 0
    fi

    if cmp -s "$tmp" "$rc_file"; then
      rm -f "$tmp"
    else
      mv "$tmp" "$rc_file"
    fi
  fi

  log "Configured labwc touch mapping: output=$output rc_file=$rc_file"
  labwc --reconfigure >/dev/null 2>&1 || true
}

supports_python() {
  local python_bin="$1"
  "$python_bin" - <<'PY' >/dev/null 2>&1
import http.server
import serial
PY
}

startup_stage() {
  local boot_seconds="unknown" ignored
  if [[ -r /proc/uptime ]]; then
    read -r boot_seconds ignored < /proc/uptime || true
  fi
  log "[startup] bootSeconds=$boot_seconds $*"
}

startup_stage python-selection started
PYTHON_BIN="${LAUNCHPAD_PYTHON_BIN:-}"
if [[ -n "$PYTHON_BIN" ]]; then
  if [[ ! -x "$PYTHON_BIN" ]] || ! supports_python "$PYTHON_BIN"; then
    echo "LAUNCHPAD_PYTHON_BIN is invalid or lacks pyserial: $PYTHON_BIN" >&2
    exit 1
  fi
else
  for candidate in \
    "$ROOT_DIR/.venv/bin/python" \
    "$HOUSTON_DIR/conv/.venv/bin/python" \
    "$(command -v python3 2>/dev/null || true)"; do
    [[ -n "$candidate" ]] || continue
    if [[ -x "$candidate" ]] && supports_python "$candidate"; then
      PYTHON_BIN="$candidate"
      break
    fi
  done
fi

if [[ -z "$PYTHON_BIN" ]]; then
  echo "Launchpad requires Python 3 with pyserial. Run $ROOT_DIR/main.sh init, or install requirements into $ROOT_DIR/.venv." >&2
  exit 1
fi

if [[ ! -f "$APP_FILE" ]]; then
  echo "Launchpad entrypoint missing: $APP_FILE" >&2
  exit 1
fi

startup_stage python-selection finished

assets_valid() {
  "$PYTHON_BIN" "$ASSET_VALIDATOR" "${LAUNCHPAD_UI_DIST:-$ROOT_DIR/ui/dist}" "${LAUNCHPAD_EXTENSION_DIR:-$ROOT_DIR/webkiosk/dismiss_extension}"
}

startup_stage assets-validation started
# Production images ship complete browser assets. Rebuilding at boot introduces
# a network dependency and source timestamps can change when an image is copied
# or the clock is corrected. The kiosk wrapper explicitly disables such builds.
if setting_disabled "${LAUNCHPAD_RUNTIME_BUILD:-1}"; then
  if ! assets_valid; then
    log "Packaged UI assets are incomplete; runtime builds are disabled. Refusing to start this bundle."
    exit 1
  fi
elif ! assets_valid \
  || find "$SHARED_OSK_SOURCE" -type f -newer "$WEBKIOSK_OSK_BUNDLE" -print -quit 2>/dev/null | grep -q .; then
  if [[ ! -x "$BUILD_SCRIPT" ]]; then
    echo "Launchpad UI is missing or incomplete and the build script is unavailable: $BUILD_SCRIPT" >&2
    exit 1
  fi
  echo "Launchpad UI or shared webkiosk keyboard bundle is missing or stale; building it now..."
  "$BUILD_SCRIPT"
  assets_valid
fi

startup_stage assets-validation finished
cd "$ROOT_DIR"
startup_stage display-setup started
rotate_wayland_display || log "Wayland display rotation failed; continuing"
configure_labwc_touch || log "labwc touch mapping failed; continuing"
startup_stage display-setup finished
# Launchpad is a single-instance kiosk.  A prior process can survive an
# interrupted session, in which case it would otherwise keep port 8764 bound
# and leave the newly launched kiosk on a black screen.
startup_stage stale-process-cleanup started
if [[ -x "$KILL_SCRIPT" ]]; then
  "$KILL_SCRIPT"
fi
startup_stage stale-process-cleanup finished
startup_stage python-main started
exec "$PYTHON_BIN" "$APP_FILE" "$@"
