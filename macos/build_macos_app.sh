#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
APP_PATH="$SCRIPT_DIR/Mist AP Replicator.app"
LAUNCHER_PATH="$SCRIPT_DIR/run_mist_ap_replicator.command"

rm -rf "$APP_PATH"

osacompile -o "$APP_PATH" <<EOF
tell application "Terminal"
  activate
  do script quoted form of "$LAUNCHER_PATH"
end tell
EOF

echo "Built macOS launcher app at: $APP_PATH"