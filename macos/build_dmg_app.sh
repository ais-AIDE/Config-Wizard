#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
DIST_DIR="$REPO_ROOT/dist"
DMG_ROOT="$DIST_DIR/dmg_root"
DMG_PATH="$DIST_DIR/Mist_AP_Replicator.dmg"
APP_PATH="$DIST_DIR/Mist AP Replicator.app"
RW_DMG_PATH="$DIST_DIR/Mist_AP_Replicator_rw.dmg"
MOUNT_POINT="$DIST_DIR/dmg_mount"
BACKGROUND_DIR="$DMG_ROOT/.background"
BACKGROUND_PATH="$BACKGROUND_DIR/background.png"
ASSET_BACKGROUND="$REPO_ROOT/macos/generated_assets/dmg_background.png"
VOL_NAME="Mist AP Replicator"
BUILD_PYTHON="$REPO_ROOT/.venv/bin/python"
DMG_SIZE_MB=""

if [[ ! -x "$BUILD_PYTHON" ]]; then
  BUILD_PYTHON="python3"
fi

calc_dmg_size_mb() {
  local src_kb buffer_mb size_mb
  src_kb="$(du -sk "$DMG_ROOT" | awk '{print $1}')"
  buffer_mb=256
  size_mb="$(( (src_kb + 1023) / 1024 + buffer_mb ))"
  if (( size_mb < 512 )); then
    size_mb=512
  fi
  printf '%s' "$size_mb"
}

"$BUILD_PYTHON" "$REPO_ROOT/macos/build_brand_assets.py"

"$REPO_ROOT/macos/build_standalone_macos_app.sh"

if [[ -n "${MIST_CODESIGN_IDENTITY:-}" ]]; then
  "$REPO_ROOT/macos/sign_app.sh" "$APP_PATH"
fi

rm -rf "$DMG_ROOT" "$DMG_PATH" "$RW_DMG_PATH" "$MOUNT_POINT"
mkdir -p "$DMG_ROOT" "$BACKGROUND_DIR"
cp -R "$APP_PATH" "$DMG_ROOT/Mist AP Replicator.app"
cp "$ASSET_BACKGROUND" "$BACKGROUND_PATH"
ln -s /Applications "$DMG_ROOT/Applications"
cat > "$DMG_ROOT/README.txt" <<'EOF'
Mist AP Replicator

1. Drag "Mist AP Replicator.app" to Applications.
2. Open the app.
3. On first launch the app installs its local Python environment into your user Library.
4. The app opens in its own native macOS window.

Logs live under ~/Library/Application Support/Mist AP Replicator/logs
EOF

DMG_SIZE_MB="$(calc_dmg_size_mb)"

hdiutil create \
  -volname "$VOL_NAME" \
  -size "${DMG_SIZE_MB}m" \
  -srcfolder "$DMG_ROOT" \
  -ov \
  -format UDRW \
  "$RW_DMG_PATH"

hdiutil attach -readwrite -noverify -noautoopen "$RW_DMG_PATH" -mountpoint "$MOUNT_POINT" >/dev/null

osascript <<EOF
tell application "Finder"
  tell disk "$(basename "$MOUNT_POINT")"
    open
    set current view of container window to icon view
    set toolbar visible of container window to false
    set statusbar visible of container window to false
    set bounds of container window to {120, 120, 980, 640}
    set theViewOptions to the icon view options of container window
    set arrangement of theViewOptions to not arranged
    set icon size of theViewOptions to 144
    set text size of theViewOptions to 16
    set background picture of theViewOptions to file ".background:background.png"
    set position of item "Mist AP Replicator.app" of container window to {240, 280}
    set position of item "Applications" of container window to {620, 280}
    set position of item "README.txt" of container window to {430, 470}
    close
    open
    update without registering applications
    delay 2
  end tell
end tell
EOF

sync
hdiutil detach "$MOUNT_POINT"

hdiutil convert "$RW_DMG_PATH" -format UDZO -imagekey zlib-level=9 -o "$DMG_PATH"
rm -f "$RW_DMG_PATH"

if [[ -n "${MIST_CODESIGN_IDENTITY:-}" ]]; then
  codesign --force --timestamp --sign "$MIST_CODESIGN_IDENTITY" "$DMG_PATH"
fi

if [[ -n "${MIST_NOTARY_PROFILE:-}" ]]; then
  "$REPO_ROOT/macos/notarize_dmg.sh" "$DMG_PATH" "$APP_PATH"
fi

rm -rf "$DMG_ROOT" "$MOUNT_POINT"

echo "Built DMG: $DMG_PATH"