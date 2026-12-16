#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
require_action

case "$ACTION" in
  install|update)
    if have_command steamlink || have_command steam-link; then
      echo "Steam Link is already available."
    else
      echo "Installing Steam Link from apt package sources."
      apt_install steamlink
    fi
    ;;
  uninstall)
    if have_command apt-get; then
      sudo apt-get remove -y steamlink
    else
      echo "apt-get is not available on this system." >&2
      exit 1
    fi
    ;;
  status)
    if have_command steamlink || have_command steam-link; then
      echo "installed"
    else
      echo "missing"
    fi
    ;;
esac
