#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$ROOT_DIR/bin"

list_commands() {
  find "$BIN_DIR" -maxdepth 1 -type f -name '*.sh' -printf '%f\n' | sort | sed 's/\.sh$//'
}

usage() {
  echo "Usage: ./main.sh <command> [args...]"
  echo
  echo "Available commands:"
  list_commands | sed 's/^/  /'
}

if [[ $# -eq 0 ]]; then
  usage
  exit 1
fi

COMMAND="$1"
shift

SCRIPT_PATH="$BIN_DIR/$COMMAND.sh"

if [[ ! -f "$SCRIPT_PATH" ]]; then
  echo "Unknown command: $COMMAND" >&2
  usage >&2
  exit 1
fi

if [[ ! -x "$SCRIPT_PATH" ]]; then
  chmod +x "$SCRIPT_PATH"
fi

exec "$SCRIPT_PATH" "$@"
