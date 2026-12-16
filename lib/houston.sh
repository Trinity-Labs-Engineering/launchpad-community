#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
require_action

case "$ACTION" in
  install)
    not_fully_implemented "Houston"
    echo "Future install path: clone the public Houston repository into $HOUSTON_DIR."
    ;;
  update)
    if [[ -d "$HOUSTON_DIR/.git" ]]; then
      git -C "$HOUSTON_DIR" pull --ff-only
    else
      not_fully_implemented "Houston"
      echo "Houston git checkout not found at $HOUSTON_DIR."
    fi
    ;;
  uninstall)
    not_fully_implemented "Houston"
    echo "Houston is the standard Artemis application and is not removed by Launchpad yet." >&2
    exit 1
    ;;
  status)
    [[ -x "$HOUSTON_DIR/main.sh" ]] && echo "installed" || echo "missing"
    ;;
esac
