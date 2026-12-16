#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
require_action

case "$ACTION" in
  install)
    not_fully_implemented "Groovebox"
    echo "Groovebox is supplied as part of the Artemis system image."
    ;;
  update)
    echo "Groovebox updates are managed by the Artemis system."
    ;;
  uninstall)
    echo "Groovebox is a standard Artemis application and cannot be removed independently." >&2
    exit 1
    ;;
  status)
    [[ -x "$GROOVEBOX_DIR/main.sh" ]] && echo "installed" || echo "missing"
    ;;
esac
