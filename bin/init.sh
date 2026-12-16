#!/usr/bin/env bash
if [[ -e /etc/artemis/build-profile || -e /etc/rauc/system.conf ]]; then
  /usr/local/sbin/artemis-source-policy || exit 1
fi
# Install the system and JavaScript dependencies required to build and run
# Launchpad on Debian/Ubuntu systems.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UI_DIR="$ROOT_DIR/ui"
VENV_DIR="$ROOT_DIR/.venv"
PYTHON_REQUIREMENTS="$ROOT_DIR/requirements.txt"

skip_system_deps=0
case "${ARTEMIS_SKIP_SYSTEM_DEPS:-}" in
  1|true|TRUE|yes|YES|on|ON)
    skip_system_deps=1
    ;;
esac

skip_ui_build=0
case "${ARTEMIS_SKIP_UI_BUILD:-}" in
  1|true|TRUE|yes|YES|on|ON)
    skip_ui_build=1
    ;;
esac

if [[ ! -f "$UI_DIR/package.json" || ! -f "$UI_DIR/package-lock.json" ]]; then
  echo "Launchpad UI package files are missing from $UI_DIR." >&2
  exit 1
fi

if [[ "$skip_system_deps" -eq 1 ]]; then
  echo "Skipping Launchpad system dependencies (ARTEMIS_SKIP_SYSTEM_DEPS=1)."
else
  if ! command -v apt-get >/dev/null 2>&1; then
    echo "This initializer currently supports Debian/Ubuntu systems (apt-get is required)." >&2
    exit 1
  fi

  if ! command -v sudo >/dev/null 2>&1; then
    echo "Launchpad initialization needs sudo to install system packages." >&2
    exit 1
  fi

  echo "Installing Launchpad system dependencies..."
  sudo apt-get update
  sudo apt-get install -y \
    apulse \
    bluez \
    gcc \
    gir1.2-gtk-3.0 \
    gir1.2-gtklayershell-0.1 \
    gir1.2-vte-2.91 \
    git \
    jackd2 \
    libasound2-plugins \
    network-manager \
    python3 \
    python3-gi \
    python3-pip \
    python3-serial \
    python3-venv \
    qrencode \
    wtype

  if ! sudo apt-get install -y chromium; then
    sudo apt-get install -y chromium-browser
  fi

  if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
    if ! sudo apt-get install -y nodejs npm; then
      sudo apt-get install -y nodejs
    fi
  fi
fi

required_commands=(apulse git jack_connect jack_lsp nmcli python3 wtype)
if [[ "$skip_ui_build" -eq 0 ]]; then
  required_commands+=(node npm)
fi
for command in "${required_commands[@]}"; do
  if ! command -v "$command" >/dev/null 2>&1; then
    echo "Dependency installation completed, but '$command' is still unavailable." >&2
    exit 1
  fi
done

python3 - <<'PY'
import gi
for namespace, version in (("Gtk", "3.0"), ("GtkLayerShell", "0.1"), ("Vte", "2.91")):
    gi.require_version(namespace, version)
from gi.repository import Gtk, GtkLayerShell, Vte
assert Gtk and GtkLayerShell and Vte
print("Launchpad native recovery GTK runtime ready.")
PY

if ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1; then
  echo "Dependency installation completed, but Chromium is still unavailable." >&2
  exit 1
fi

if [[ "$skip_ui_build" -eq 0 ]]; then
  node_version="$(node --version)"
  node_major="$(printf '%s\n' "$node_version" | sed -E 's/^v([0-9]+).*/\1/')"
  node_minor="$(printf '%s\n' "$node_version" | sed -E 's/^v[0-9]+\.([0-9]+).*/\1/')"
  if ! { [[ "$node_major" -eq 20 && "$node_minor" -ge 19 ]] ||
         [[ "$node_major" -eq 22 && "$node_minor" -ge 12 ]] ||
         [[ "$node_major" -gt 22 ]]; }; then
    echo "Launchpad requires Node.js ^20.19.0 or >=22.12.0; found $node_version." >&2
    exit 1
  fi
fi

echo "Preparing Launchpad Python virtual environment..."
python3 -m venv "$VENV_DIR"
if [[ "${ARTEMIS_SKIP_PIP_UPGRADE:-0}" != "1" ]]; then
  "$VENV_DIR/bin/python" -m pip install --upgrade pip
fi
"$VENV_DIR/bin/python" -m pip install -r "$PYTHON_REQUIREMENTS"

"$VENV_DIR/bin/python" - <<'PY'
import serial
print(f"Launchpad Python serial support ready: pyserial {serial.VERSION}")
PY

if [[ "$skip_system_deps" -eq 0 ]]; then
  if getent group dialout >/dev/null 2>&1; then
    sudo usermod -aG dialout "$USER"
  fi

  if [[ -e /dev/ttyAMA0 ]]; then
    echo "Protecting Artemis footswitch UART from modem probing..."
    printf '%s\n' \
      '# Launchpad footswitch UART: do not let ModemManager probe the Artemis control port.' \
      'SUBSYSTEM=="tty", KERNEL=="ttyAMA0", ENV{ID_MM_DEVICE_IGNORE}="1", ENV{ID_MM_PORT_IGNORE}="1", ENV{ID_MM_CANDIDATE}="0"' \
      | sudo tee /etc/udev/rules.d/99-launchpad-artemis-uart.rules >/dev/null
    sudo udevadm control --reload-rules || true
    sudo udevadm trigger --subsystem-match=tty --sysname-match=ttyAMA0 || true
  fi
fi

if [[ "$skip_ui_build" -eq 1 ]]; then
  echo "Using prebuilt Launchpad UI assets."
else
  echo "Installing locked UI dependencies..."
  npm --prefix "$UI_DIR" ci

  echo "Building Launchpad UI..."
  "$ROOT_DIR/bin/build.sh"
fi

python3 "$ROOT_DIR/bin/validate_assets.py" "$UI_DIR/dist" "$ROOT_DIR/webkiosk/dismiss_extension"


echo "Launchpad is ready. Start it with: $ROOT_DIR/start_launchpad.sh"
