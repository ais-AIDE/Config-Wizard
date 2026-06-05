#!/bin/zsh
# Launcher embedded inside Config Wizard.app — installs/refreshes the payload
# under ~/Library/Application Support/Config Wizard and starts the Streamlit
# + native window.
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
PAYLOAD_ZIP="$SCRIPT_DIR/payload.zip"
VERSION_FILE="$SCRIPT_DIR/payload_version.txt"
APP_SUPPORT_ROOT="$HOME/Library/Application Support/Config Wizard"
INSTALL_ROOT="$APP_SUPPORT_ROOT/app"
LOG_DIR="$APP_SUPPORT_ROOT/logs"

mkdir -p "$APP_SUPPORT_ROOT" "$LOG_DIR"
exec >>"$LOG_DIR/launch.log" 2>&1
echo "── Config Wizard launch $(date '+%Y-%m-%d %H:%M:%S') ─────────────────────────"

if [[ ! -f "$PAYLOAD_ZIP" ]]; then
  echo "Missing payload archive: $PAYLOAD_ZIP" >&2
  exit 1
fi

payload_version="unknown"
[[ -f "$VERSION_FILE" ]] && payload_version="$(<"$VERSION_FILE")"

installed_version=""
[[ -f "$INSTALL_ROOT/.payload_version" ]] && installed_version="$(<"$INSTALL_ROOT/.payload_version")"

if [[ ! -d "$INSTALL_ROOT" || "$installed_version" != "$payload_version" ]]; then
  echo "Installing payload $payload_version → $INSTALL_ROOT"
  rm -rf "$INSTALL_ROOT"
  mkdir -p "$INSTALL_ROOT"
  ditto -x -k "$PAYLOAD_ZIP" "$INSTALL_ROOT"
  printf '%s' "$payload_version" > "$INSTALL_ROOT/.payload_version"
fi

VENV_PY="$INSTALL_ROOT/.venv/bin/python"

# Embedded venv (preferred). If it imports cleanly, we're done — no network needed.
if [[ -x "$VENV_PY" ]] && "$VENV_PY" -c 'import streamlit, webview' >/dev/null 2>&1; then
  echo "Using embedded venv"
else
  echo "Embedded venv missing or incomplete — bootstrapping (needs internet)"
  rm -rf "$INSTALL_ROOT/.venv"
  /usr/bin/python3 -m venv "$INSTALL_ROOT/.venv"
  "$VENV_PY" -m pip install --upgrade pip
  "$VENV_PY" -m pip install -r "$INSTALL_ROOT/requirements.txt"
  "$VENV_PY" -m pip install -r "$INSTALL_ROOT/mist-ap-replicator/requirements.txt"
fi

export CONFIG_WIZARD_INSTALL_ROOT="$INSTALL_ROOT"
export CONFIG_WIZARD_LOG_DIR="$LOG_DIR"
export MIST_REPLICATOR_DIR="$INSTALL_ROOT/mist-ap-replicator"
exec "$VENV_PY" "$INSTALL_ROOT/desktop.py"
