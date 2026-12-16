#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ARTEMIS_RECOVERY="$SCRIPT_DIR/appman/artemis.sh"

if [[ ! -r "$ARTEMIS_RECOVERY" ]]; then
  printf 'Artemis recovery tool is missing: %s\n' "$ARTEMIS_RECOVERY" >&2
  exit 1
fi

cd "$SCRIPT_DIR"
exec /bin/bash "$ARTEMIS_RECOVERY"
