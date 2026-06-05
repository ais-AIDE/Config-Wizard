#!/bin/zsh
# Build a self-contained Config Wizard.app bundle that embeds:
#   * config-wizard/       (this folder)
#   * mist-ap-replicator/  (sibling repo)
#
# The resulting app installs/refreshes a payload under
#   ~/Library/Application Support/Config Wizard/app
# on first launch and opens a native window pointing at the local Streamlit.

set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
REPLICATOR_DIR="${MIST_REPLICATOR_DIR:-${REPO_ROOT:h}/mist-ap-replicator}"
DIST_DIR="$REPO_ROOT/dist"
BUILD_DIR="$DIST_DIR/standalone_build"
PAYLOAD_DIR="$BUILD_DIR/payload"
APP_PATH="$DIST_DIR/Config Wizard.app"
RESOURCE_DIR="$APP_PATH/Contents/Resources"
PAYLOAD_ZIP="$RESOURCE_DIR/payload.zip"
VERSION_FILE="$RESOURCE_DIR/payload_version.txt"
PAYLOAD_VERSION="$(date +%Y%m%d%H%M%S)"
VENV_CACHE_ROOT="$DIST_DIR/embedded_venv_cache"
EMBEDDED_PYTHON="${CONFIG_WIZARD_EMBEDDED_PYTHON:-/usr/bin/python3}"

if [[ ! -d "$REPLICATOR_DIR" ]]; then
  echo "mist-ap-replicator not found at: $REPLICATOR_DIR" >&2
  echo "Set MIST_REPLICATOR_DIR to its absolute path and re-run." >&2
  exit 1
fi

echo "Using mist-ap-replicator: $REPLICATOR_DIR"
echo "Using embedded Python:    $EMBEDDED_PYTHON"

rm -rf "$BUILD_DIR" "$APP_PATH"
mkdir -p "$PAYLOAD_DIR" "$DIST_DIR" "$VENV_CACHE_ROOT"

# 1. Copy Config Wizard source into payload root.
rsync -a \
  --exclude '.git' \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude 'dist' \
  --exclude 'logs' \
  "$REPO_ROOT/" "$PAYLOAD_DIR/"

# 2. Copy mist-ap-replicator into payload (sibling folder).
mkdir -p "$PAYLOAD_DIR/mist-ap-replicator"
rsync -a \
  --exclude '.git' \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude 'bundles' \
  --exclude 'logs' \
  --exclude 'secrets' \
  --exclude 'dist' \
  "$REPLICATOR_DIR/" "$PAYLOAD_DIR/mist-ap-replicator/"

# 3. Build (or reuse) an embedded venv with ALL deps preinstalled,
#    so the shipped DMG works fully offline on the target Mac.
QA_REQS="$PAYLOAD_DIR/requirements.txt"
REPL_REQS="$PAYLOAD_DIR/mist-ap-replicator/requirements.txt"
reqs_hash="$(cat "$QA_REQS" "$REPL_REQS" | shasum -a 256 | awk '{print $1}')"
python_version="$("$EMBEDDED_PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
cache_key="py${python_version}-${reqs_hash}"
cache_dir="$VENV_CACHE_ROOT/$cache_key"

if [[ ! -x "$cache_dir/bin/python" ]]; then
  echo "Creating embedded venv cache: $cache_key"
  rm -rf "$cache_dir"
  "$EMBEDDED_PYTHON" -m venv "$cache_dir"
  "$cache_dir/bin/python" -m pip install --upgrade pip
  "$cache_dir/bin/python" -m pip install -r "$QA_REQS"
  "$cache_dir/bin/python" -m pip install -r "$REPL_REQS"
else
  echo "Reusing embedded venv cache: $cache_key"
fi

# Sanity check the cached env before shipping it.
"$cache_dir/bin/python" -c "import streamlit, webview, requests; print('embedded-runtime-ok')"

# Copy the cached venv into the payload.
rm -rf "$PAYLOAD_DIR/.venv"
mkdir -p "$PAYLOAD_DIR/.venv"
rsync -a "$cache_dir/" "$PAYLOAD_DIR/.venv/"
printf '%s' "$cache_key" > "$PAYLOAD_DIR/.venv/.cache_key"

# 4. Build the .app FIRST (osacompile refuses if the path already exists).
osacompile -o "$APP_PATH" <<'EOF'
do shell script quoted form of (POSIX path of (path to me) & "Contents/Resources/launch_embedded_app.sh") & " >/tmp/config_wizard_app.log 2>&1 &"
EOF

# 5. Drop the launcher + payload into the app's Resources dir.
mkdir -p "$RESOURCE_DIR"
cp "$SCRIPT_DIR/launch_embedded_app.sh" "$RESOURCE_DIR/launch_embedded_app.sh"
chmod +x "$RESOURCE_DIR/launch_embedded_app.sh"
(cd "$PAYLOAD_DIR" && ditto -c -k --sequesterRsrc . "$PAYLOAD_ZIP")
printf '%s' "$PAYLOAD_VERSION" > "$VERSION_FILE"

# 5b. Generate (if missing) and install the app icon.
ICON_SRC="$SCRIPT_DIR/assets/ConfigWizard.icns"
if [[ ! -f "$ICON_SRC" ]]; then
  echo "Generating app icon..."
  "$cache_dir/bin/python" "$SCRIPT_DIR/make_icon.py" || true
fi
if [[ -f "$ICON_SRC" ]]; then
  cp "$ICON_SRC" "$RESOURCE_DIR/ConfigWizard.icns"
fi

# 5. Update Info.plist metadata.
plist_set() {
  local key="$1" type="$2" value="$3"
  local plist="$APP_PATH/Contents/Info.plist"
  if /usr/libexec/PlistBuddy -c "Print :$key" "$plist" >/dev/null 2>&1; then
    /usr/libexec/PlistBuddy -c "Set :$key $value" "$plist"
  else
    /usr/libexec/PlistBuddy -c "Add :$key $type $value" "$plist"
  fi
}
plist_set "CFBundleName"             string "Config Wizard"
plist_set "CFBundleDisplayName"      string "Config Wizard"
plist_set "CFBundleIdentifier"       string "com.mistsys.config-wizard"
plist_set "CFBundleShortVersionString" string "1.0"
plist_set "CFBundleVersion"          string "$PAYLOAD_VERSION"
plist_set "LSMinimumSystemVersion"   string "12.0"
plist_set "LSUIElement"              bool   true   # don't show Dock icon for the AppleScript host
if [[ -f "$RESOURCE_DIR/ConfigWizard.icns" ]]; then
  plist_set "CFBundleIconFile"         string "ConfigWizard"
  plist_set "CFBundleIconName"         string "ConfigWizard"
fi

touch "$APP_PATH"
codesign --force --sign - "$APP_PATH" >/dev/null 2>&1 || true

rm -rf "$BUILD_DIR"

echo ""
echo "Built: $APP_PATH"
echo "Open with:  open \"$APP_PATH\""
