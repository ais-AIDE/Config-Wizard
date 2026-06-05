#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
DMG_PATH="${1:-$REPO_ROOT/dist/Mist_AP_Replicator.dmg}"
APP_PATH="${2:-$REPO_ROOT/dist/Mist AP Replicator.app}"
PROFILE="${MIST_NOTARY_PROFILE:-}"

if [[ -z "$PROFILE" ]]; then
  echo "Missing notary profile. Set MIST_NOTARY_PROFILE to a notarytool keychain profile name." >&2
  exit 1
fi

if [[ ! -f "$DMG_PATH" ]]; then
  echo "DMG not found: $DMG_PATH" >&2
  exit 1
fi

xcrun notarytool submit "$DMG_PATH" --keychain-profile "$PROFILE" --wait
xcrun stapler staple "$APP_PATH"
xcrun stapler staple "$DMG_PATH"
echo "Notarized and stapled: $DMG_PATH"