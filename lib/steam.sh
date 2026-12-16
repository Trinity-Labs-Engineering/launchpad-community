#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
require_action

page_size="$(getconf PAGESIZE 2>/dev/null || echo 0)"

case "$ACTION" in
  install|update)
    if [[ "$page_size" != "4096" ]]; then
      echo "Steam requires a 4k kernel page size. This device reports $page_size bytes." >&2
      exit 1
    fi
    not_fully_implemented "Steam"
    echo "Device page size is compatible. Add the tested Steam install flow here."
    ;;
  uninstall)
    not_fully_implemented "Steam"
    echo "Uninstall will be enabled after the install flow is tested." >&2
    exit 1
    ;;
  status)
    if have_command steam; then
      echo "installed"
    else
      echo "missing; page_size=$page_size"
    fi
    ;;
esac
