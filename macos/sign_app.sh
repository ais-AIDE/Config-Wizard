#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
APP_PATH="${1:-$REPO_ROOT/dist/Mist AP Replicator.app}"
IDENTITY="${MIST_CODESIGN_IDENTITY:-${2:-}}"
ENTITLEMENTS="$SCRIPT_DIR/entitlements.plist"

if [[ -z "$IDENTITY" ]]; then
  echo "Missing signing identity. Set MIST_CODESIGN_IDENTITY or pass it as the second argument." >&2
  exit 1
fi

if [[ ! -d "$APP_PATH" ]]; then
  echo "App not found: $APP_PATH" >&2
  exit 1
fi

codesign --force --deep --timestamp --options runtime --entitlements "$ENTITLEMENTS" --sign "$IDENTITY" "$APP_PATH"
codesign --verify --deep --strict --verbose=2 "$APP_PATH"
echo "Signed app: $APP_PATH"