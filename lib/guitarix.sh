#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
require_action

case "$ACTION" in
  install|update)
    not_fully_implemented "Guitarix"
    if have_command guitarix; then
      echo "Guitarix is already available."
    else
      echo "Suggested package path when enabled: apt install guitarix."
    fi
    ;;
  uninstall)
    not_fully_implemented "Guitarix"
    echo "Uninstall is intentionally disabled until the Artemis audio dependency contract is tested." >&2
    exit 1
    ;;
  status)
    have_command guitarix && echo "installed" || echo "missing"
    ;;
esac
