#!/usr/bin/env bash
if [[ -e /etc/artemis/build-profile || -e /etc/rauc/system.conf ]]; then
  /usr/local/sbin/artemis-source-policy || exit 1
fi
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UI_DIR="$ROOT_DIR/ui"
DIST_DIR="$UI_DIR/dist"
STAGE_DIR=""
OSK_STAGE_DIR=""
BACKUP_DIR=""

cleanup() {
  if [[ -n "$STAGE_DIR" && -d "$STAGE_DIR" ]]; then
    rm -rf -- "$STAGE_DIR"
  fi
  if [[ -n "$BACKUP_DIR" && -d "$BACKUP_DIR" ]]; then
    rm -rf -- "$BACKUP_DIR"
  fi
  if [[ -n "$OSK_STAGE_DIR" && -d "$OSK_STAGE_DIR" ]]; then
    rm -rf -- "$OSK_STAGE_DIR"
  fi
}
trap cleanup EXIT

if [[ ! -d "$UI_DIR" ]]; then
  echo "Launchpad UI directory missing: $UI_DIR" >&2
  exit 1
fi

if ! command -v npm >/dev/null 2>&1; then
  echo "Launchpad build requires npm." >&2
  exit 1
fi

ui_dependencies_ready() {
  [[ -x "$UI_DIR/node_modules/.bin/tsc" ]] &&
    [[ -x "$UI_DIR/node_modules/.bin/vite" ]] &&
    (cd "$UI_DIR" && node -e "require.resolve('@xterm/xterm'); require.resolve('@xterm/addon-fit')" >/dev/null 2>&1)
}

if ! ui_dependencies_ready; then
  # A failed npm ci can leave enough runtime packages behind to pass a
  # superficial dependency check, while omitting the build-time tools.  Use
  # npm ci to restore the lockfile state and allow slow registry connections
  # enough time to complete rather than failing the subsequent build with a
  # misleading "tsc: not found" error.
  npm --prefix "$UI_DIR" ci --no-audit --prefer-offline \
    --fetch-timeout=600000 \
    --fetch-retries=5 \
    --fetch-retry-mintimeout=10000 \
    --fetch-retry-maxtimeout=120000
fi

STAGE_DIR="$(mktemp -d "$UI_DIR/.dist-stage.XXXXXX")"
OSK_STAGE_DIR="$(mktemp -d "$ROOT_DIR/webkiosk/.osk-stage.XXXXXX")"
npm --prefix "$UI_DIR" run build -- --outDir "$STAGE_DIR" --emptyOutDir
npm --prefix "$UI_DIR" run build:webkiosk-osk -- --outDir "$OSK_STAGE_DIR"
python3 "$ROOT_DIR/bin/validate_assets.py" "$STAGE_DIR" "$OSK_STAGE_DIR"

if [[ -d "$DIST_DIR" ]]; then
  BACKUP_DIR="$UI_DIR/.dist-previous.$$"
  mv -- "$DIST_DIR" "$BACKUP_DIR"
fi

if ! mv -- "$STAGE_DIR" "$DIST_DIR"; then
  if [[ -n "$BACKUP_DIR" && -d "$BACKUP_DIR" ]]; then
    mv -- "$BACKUP_DIR" "$DIST_DIR"
    BACKUP_DIR=""
  fi
  exit 1
fi
STAGE_DIR=""
for suffix in js css; do
  mv -- "$OSK_STAGE_DIR/onscreen-keyboard.$suffix" "$ROOT_DIR/webkiosk/dismiss_extension/onscreen-keyboard.$suffix"
  sync -f "$ROOT_DIR/webkiosk/dismiss_extension/onscreen-keyboard.$suffix"
done

# Ensure the completed bundle reaches persistent storage before a reboot can
# interrupt delayed writes and leave zero-length kiosk assets behind.
sync -f "$DIST_DIR/index.html"
find "$DIST_DIR/assets" -type f -exec sync -f {} \;
