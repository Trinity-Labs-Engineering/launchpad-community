#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
require_action

case "$ACTION" in
  install)
    not_fully_implemented "Bosca Ceoil Blue"
    echo "Future install path: clone the public Bosca Ceoil Blue fork into $BOSCA_CEOIL_DIR."
    ;;
  update)
    if [[ -d "$BOSCA_CEOIL_DIR/.git" ]]; then
      git -C "$BOSCA_CEOIL_DIR" pull --ff-only
    else
      not_fully_implemented "Bosca Ceoil Blue"
      echo "Bosca Ceoil Blue checkout not found."
    fi
    ;;
  uninstall)
    not_fully_implemented "Bosca Ceoil Blue"
    echo "Uninstall will be enabled once the install path is final." >&2
    exit 1
    ;;
  status)
    [[ -x "$BOSCA_CEOIL_DIR/run.sh" ]] && echo "installed" || echo "missing"
    ;;
esac
