#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
DIST_DIR="$REPO_ROOT/dist"
BUNDLE_ROOT="$DIST_DIR/Mist AP Replicator macOS"
APP_COPY_ROOT="$BUNDLE_ROOT/mist-ap-replicator"
ZIP_PATH="$DIST_DIR/Mist_AP_Replicator_macOS.zip"

rm -rf "$BUNDLE_ROOT" "$ZIP_PATH"
mkdir -p "$BUNDLE_ROOT"

rsync -a \
  --exclude '.git' \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude 'bundles' \
  --exclude 'logs' \
  --exclude 'secrets' \
  --exclude 'dist' \
  "$REPO_ROOT/" "$APP_COPY_ROOT/"

chmod +x \
  "$APP_COPY_ROOT/macos/run_mist_ap_replicator.command" \
  "$APP_COPY_ROOT/macos/build_macos_app.sh" \
  "$APP_COPY_ROOT/macos/build_portable_macos_bundle.sh"

"$APP_COPY_ROOT/macos/build_macos_app.sh"
cp -R "$APP_COPY_ROOT/macos/Mist AP Replicator.app" "$BUNDLE_ROOT/Mist AP Replicator.app"
cp "$APP_COPY_ROOT/macos/run_mist_ap_replicator.command" "$BUNDLE_ROOT/run_mist_ap_replicator.command"

cat > "$BUNDLE_ROOT/README.txt" <<'EOF'
Mist AP Replicator macOS bundle

1. Open the bundled "Mist AP Replicator.app" or run ./run_mist_ap_replicator.command.
2. The first launch creates a local .venv inside the bundled app folder and installs requirements.
3. Then open http://localhost:8501 in a browser if it does not open automatically.

This bundle is self-contained for sharing: no separate source checkout is required.
EOF

ditto -c -k --sequesterRsrc --keepParent "$BUNDLE_ROOT" "$ZIP_PATH"

echo "Built portable macOS folder: $BUNDLE_ROOT"
echo "Built portable macOS zip: $ZIP_PATH"