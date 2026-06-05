#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
APP_PATH="${1:-$REPO_ROOT/dist/Mist AP Replicator.app}"
DMG_PATH="${2:-$REPO_ROOT/dist/Mist_AP_Replicator.dmg}"
exit_code=0

run_check() {
  local label="$1"
  shift

  echo "== $label =="
  if "$@"; then
    echo "PASS: $label"
  else
    echo "FAIL: $label" >&2
    exit_code=1
  fi
  echo
}

if [[ -d "$APP_PATH" ]]; then
  run_check "codesign verify app" codesign --verify --deep --strict --verbose=2 "$APP_PATH"
  run_check "gatekeeper assess app" spctl -a -vv "$APP_PATH"
else
  echo "Skipping app checks, app not found: $APP_PATH" >&2
  exit_code=1
fi

if [[ -f "$DMG_PATH" ]]; then
  run_check "gatekeeper assess dmg" spctl -a -vv --type open "$DMG_PATH"
else
  echo "Skipping DMG checks, DMG not found: $DMG_PATH" >&2
  exit_code=1
fi

exit "$exit_code"