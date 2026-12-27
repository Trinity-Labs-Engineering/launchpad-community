#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
ARTEMIS_RECOVERY="$SCRIPT_DIR/appman/artemis.sh"

if [[ ! -r "$ARTEMIS_RECOVERY" ]]; then
  printf 'Artemis recovery tool is missing: %s\n' "$ARTEMIS_RECOVERY" >&2
  exit 1
fi

# If Tk could not start, allow first-time setup from VTE as well. Keep
# secrets off argv, the environment and the terminal transcript.
helper="${LAUNCHPAD_SSH_ACCESS_HELPER:-/usr/local/sbin/artemis-ssh-access}"
if [[ -x "$helper" ]] && sudo -n "$helper" status | grep -qx password_configured=0; then
  printf '\n\nSet Device Password\nUse at least six characters. Open Keyboard from the top-right menu.\n'
  while true; do
    IFS= read -rs -p 'Device Password: ' password
    printf '\n'
    IFS= read -rs -p 'Confirm Password: ' confirmation
    printf '\n'
    if [[ -n "$password" && "$password" == "$confirmation" ]] &&
        printf '%s' "$password" | sudo -n "$helper" setup-password >/dev/null; then
      unset password confirmation
      break
    fi
    printf 'Unable to save the password. Check both entries and try again.\n'
  done
fi
cd "$SCRIPT_DIR"
exec /bin/bash "$ARTEMIS_RECOVERY"
