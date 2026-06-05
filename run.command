#!/usr/bin/env bash
# Double-click launcher for Config Wizard on macOS.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"

# Default to the sibling mist-ap-replicator checkout unless overridden.
export MIST_REPLICATOR_DIR="${MIST_REPLICATOR_DIR:-$(cd "$HERE/../mist-ap-replicator" && pwd)}"

if [[ ! -d "$MIST_REPLICATOR_DIR" ]]; then
  echo "Could not find mist-ap-replicator at: $MIST_REPLICATOR_DIR" >&2
  echo "Set MIST_REPLICATOR_DIR to its absolute path and re-run." >&2
  exit 1
fi

# Create / reuse a local venv.
if [[ ! -d ".venv" ]]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
python -m pip install --quiet -r "$MIST_REPLICATOR_DIR/requirements.txt"

exec python desktop.py
