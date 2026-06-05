#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
VENV_PY="$REPO_ROOT/.venv/bin/python"

if [[ ! -x "$VENV_PY" ]]; then
  /usr/bin/python3 -m venv "$REPO_ROOT/.venv"
  "$REPO_ROOT/.venv/bin/python" -m pip install --upgrade pip
  "$REPO_ROOT/.venv/bin/python" -m pip install -r "$REPO_ROOT/requirements.txt"
fi

if ! "$VENV_PY" -c 'import streamlit' >/dev/null 2>&1; then
  "$VENV_PY" -m pip install -r "$REPO_ROOT/requirements.txt"
fi

open "http://localhost:8501"
exec "$VENV_PY" -m streamlit run "$REPO_ROOT/streamlit_app.py" --server.address 0.0.0.0 --server.port 8501