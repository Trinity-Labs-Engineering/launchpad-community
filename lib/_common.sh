#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-}"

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

ARTEMIS_HOME="$(default_artemis_home)"
HOUSTON_DIR="${HOUSTON_DIR:-$ARTEMIS_HOME/houston}"
GROOVEBOX_DIR="${GROOVEBOX_DIR:-$ARTEMIS_HOME/groovebox}"
MIXING_STATION_DIR="${MIXING_STATION_DIR:-$ARTEMIS_HOME/ms}"
BOSCA_CEOIL_DIR="${BOSCA_CEOIL_DIR:-$ARTEMIS_HOME/bosca-ceoil-blue}"

usage() {
  echo "Usage: $0 {install|update|uninstall|status}" >&2
}

require_action() {
  case "$ACTION" in
    install|update|uninstall|status) ;;
    *)
      usage
      exit 64
      ;;
  esac
}

have_command() {
  command -v "$1" >/dev/null 2>&1
}

apt_install() {
  if ! have_command apt-get; then
    echo "apt-get is not available on this system." >&2
    return 1
  fi
  sudo apt-get update
  sudo apt-get install -y "$@"
}

not_fully_implemented() {
  local app_name="$1"
  echo "$app_name support is a framework implementation in Launchpad 0.2."
}
