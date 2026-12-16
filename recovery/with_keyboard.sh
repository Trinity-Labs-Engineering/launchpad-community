#!/usr/bin/env bash
set -eu

if [[ -n ${WAYLAND_DISPLAY:-} && -n ${XDG_RUNTIME_DIR:-} ]]; then
    recovery_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
    /usr/bin/python3 "$recovery_dir/system_keyboard.py" "$$" </dev/null &
fi
exec "$@"
