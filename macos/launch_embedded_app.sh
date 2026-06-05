#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
PAYLOAD_ZIP="$SCRIPT_DIR/payload.zip"
VERSION_FILE="$SCRIPT_DIR/payload_version.txt"
APP_SUPPORT_ROOT="$HOME/Library/Application Support/Mist AP Replicator"
INSTALL_ROOT="$APP_SUPPORT_ROOT/app"
LOG_DIR="$APP_SUPPORT_ROOT/logs"

mkdir -p "$APP_SUPPORT_ROOT" "$LOG_DIR"

if [[ ! -f "$PAYLOAD_ZIP" ]]; then
  echo "Missing payload archive: $PAYLOAD_ZIP" >&2
  exit 1
fi

payload_version="unknown"
if [[ -f "$VERSION_FILE" ]]; then
  payload_version="$(<"$VERSION_FILE")"
fi

installed_version=""
if [[ -f "$INSTALL_ROOT/.payload_version" ]]; then
  installed_version="$(<"$INSTALL_ROOT/.payload_version")"
fi

if [[ ! -d "$INSTALL_ROOT" || "$installed_version" != "$payload_version" ]]; then
  rm -rf "$INSTALL_ROOT"
  mkdir -p "$INSTALL_ROOT"
  ditto -x -k "$PAYLOAD_ZIP" "$INSTALL_ROOT"
  printf '%s' "$payload_version" > "$INSTALL_ROOT/.payload_version"
fi

VENV_PY="$INSTALL_ROOT/.venv/bin/python"
if [[ ! -x "$VENV_PY" ]]; then
  /usr/bin/python3 -m venv "$INSTALL_ROOT/.venv"
  "$INSTALL_ROOT/.venv/bin/python" -m pip install --upgrade pip
  "$INSTALL_ROOT/.venv/bin/python" -m pip install -r "$INSTALL_ROOT/requirements.txt"
fi

if ! "$VENV_PY" -c 'import streamlit, webview' >/dev/null 2>&1; then
  "$VENV_PY" -m pip install -r "$INSTALL_ROOT/requirements.txt"
fi

export MIST_AP_INSTALL_ROOT="$INSTALL_ROOT"
export MIST_AP_LOG_DIR="$LOG_DIR"
exec "$VENV_PY" "$INSTALL_ROOT/desktop_app.py"