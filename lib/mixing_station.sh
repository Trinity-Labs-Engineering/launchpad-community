#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
require_action

case "$ACTION" in
  install|update)
    not_fully_implemented "Mixing Station"
    if [[ -x "$MIXING_STATION_DIR/start_mixingstation.sh" ]]; then
      echo "Mixing Station is already available."
    else
      echo "Add the tested Mixing Station install flow here once the package source is standardised."
    fi
    ;;
  uninstall)
    not_fully_implemented "Mixing Station"
    echo "Uninstall is disabled until the managed install location is standardised." >&2
    exit 1
    ;;
  status)
    [[ -x "$MIXING_STATION_DIR/start_mixingstation.sh" ]] && echo "installed" || echo "missing"
    ;;
esac
