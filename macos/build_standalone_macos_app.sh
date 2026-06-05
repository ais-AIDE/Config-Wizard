#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
DIST_DIR="$REPO_ROOT/dist"
BUILD_DIR="$DIST_DIR/standalone_build"
PAYLOAD_DIR="$BUILD_DIR/payload"
VENV_CACHE_ROOT="$DIST_DIR/embedded_venv_cache"
APP_PATH="$DIST_DIR/Mist AP Replicator.app"
RESOURCE_DIR="$APP_PATH/Contents/Resources"
PAYLOAD_ZIP="$RESOURCE_DIR/payload.zip"
VERSION_FILE="$RESOURCE_DIR/payload_version.txt"
APP_ICON="$RESOURCE_DIR/applet.icns"
PAYLOAD_VERSION="$(date +%Y%m%d%H%M%S)"
ASSET_DIR="$REPO_ROOT/macos/generated_assets"
ICONSET_DIR="$ASSET_DIR/mist.iconset"
BUILD_PYTHON="$REPO_ROOT/.venv/bin/python"
EMBEDDED_PYTHON="/usr/bin/python3"

if [[ ! -x "$BUILD_PYTHON" ]]; then
  BUILD_PYTHON="python3"
fi

prepare_embedded_venv() {
  local requirements_hash python_version cache_key cache_dir payload_python
  requirements_hash="$(shasum -a 256 "$PAYLOAD_DIR/requirements.txt" | awk '{print $1}')"
  python_version="$($EMBEDDED_PYTHON -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
  cache_key="py${python_version}-${requirements_hash}"
  cache_dir="$VENV_CACHE_ROOT/$cache_key"
  payload_python="$PAYLOAD_DIR/.venv/bin/python"

  mkdir -p "$VENV_CACHE_ROOT"

  if [[ ! -x "$cache_dir/bin/python" ]]; then
    echo "Creating embedded runtime cache: $cache_key"
    rm -rf "$cache_dir"
    "$EMBEDDED_PYTHON" -m venv "$cache_dir"
    "$cache_dir/bin/python" -m pip install --upgrade pip
    "$cache_dir/bin/python" -m pip install -r "$PAYLOAD_DIR/requirements.txt"
  else
    echo "Reusing embedded runtime cache: $cache_key"
  fi

  rm -rf "$PAYLOAD_DIR/.venv"
  mkdir -p "$PAYLOAD_DIR/.venv"
  rsync -a --delete "$cache_dir/" "$PAYLOAD_DIR/.venv/"

  "$payload_python" -c "import streamlit, webview, PIL; print('embedded-runtime-ok')"
}

rm -rf "$BUILD_DIR" "$APP_PATH"
mkdir -p "$PAYLOAD_DIR" "$DIST_DIR"

"$BUILD_PYTHON" "$REPO_ROOT/macos/build_brand_assets.py"
iconutil -c icns "$ICONSET_DIR" -o "$BUILD_DIR/applet.icns"

rsync -a \
  --exclude '.git' \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude 'bundles' \
  --exclude 'logs' \
  --exclude 'secrets' \
  --exclude 'dist' \
  "$REPO_ROOT/" "$PAYLOAD_DIR/"

prepare_embedded_venv

osacompile -o "$APP_PATH" <<'EOF'
do shell script quoted form of (POSIX path of (path to me) & "Contents/Resources/launch_embedded_app.sh") & " >/tmp/mist_ap_replicator_app.log 2>&1 &"
EOF

mkdir -p "$RESOURCE_DIR"
cp "$REPO_ROOT/macos/launch_embedded_app.sh" "$RESOURCE_DIR/launch_embedded_app.sh"
cp "$BUILD_DIR/applet.icns" "$APP_ICON"
chmod +x "$RESOURCE_DIR/launch_embedded_app.sh"
(cd "$PAYLOAD_DIR" && ditto -c -k --sequesterRsrc . "$PAYLOAD_ZIP")
printf '%s' "$PAYLOAD_VERSION" > "$VERSION_FILE"

plist_set() {
  local key="$1"
  local type="$2"
  local value="$3"
  local plist="$APP_PATH/Contents/Info.plist"
  if /usr/libexec/PlistBuddy -c "Print :$key" "$plist" >/dev/null 2>&1; then
    /usr/libexec/PlistBuddy -c "Set :$key $value" "$plist"
  else
    /usr/libexec/PlistBuddy -c "Add :$key $type $value" "$plist"
  fi
}

plist_set "CFBundleName" string "Mist AP Replicator"
plist_set "CFBundleDisplayName" string "Mist AP Replicator"
plist_set "CFBundleIdentifier" string "com.mistsys.mist-ap-replicator"
plist_set "CFBundleShortVersionString" string "1.0"
plist_set "CFBundleVersion" string "$PAYLOAD_VERSION"
plist_set "LSMinimumSystemVersion" string "12.0"
plist_set "CFBundleIconFile" string "applet"
touch "$APP_PATH"
codesign --force --sign - "$APP_PATH"

rm -rf "$BUILD_DIR"

echo "Built standalone macOS app: $APP_PATH"