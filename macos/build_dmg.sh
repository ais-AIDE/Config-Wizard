#!/bin/zsh
# Build a distributable Config_Wizard.dmg from Config Wizard.app.
# Runs build_standalone_app.sh first to ensure the .app is fresh.
set -euo pipefail

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h}"
DIST_DIR="$REPO_ROOT/dist"
APP_PATH="$DIST_DIR/Config Wizard.app"
DMG_ROOT="$DIST_DIR/dmg_root"
MOUNT_POINT="$DIST_DIR/dmg_mount"
RW_DMG_PATH="$DIST_DIR/Config_Wizard_rw.dmg"
DMG_PATH="$DIST_DIR/Config_Wizard.dmg"
VOL_NAME="Config Wizard"

"$SCRIPT_DIR/build_standalone_app.sh"

if [[ -n "${CONFIG_WIZARD_CODESIGN_IDENTITY:-}" ]]; then
  echo "Signing app with: $CONFIG_WIZARD_CODESIGN_IDENTITY"
  codesign --force --deep --timestamp --options runtime \
    --sign "$CONFIG_WIZARD_CODESIGN_IDENTITY" "$APP_PATH"
fi

rm -rf "$DMG_ROOT" "$MOUNT_POINT" "$RW_DMG_PATH" "$DMG_PATH"
mkdir -p "$DMG_ROOT"
cp -R "$APP_PATH" "$DMG_ROOT/Config Wizard.app"
ln -s /Applications "$DMG_ROOT/Applications"
cat > "$DMG_ROOT/README.txt" <<'EOF'
Config Wizard — Mist WLAN Creator

1. Drag "Config Wizard.app" to the Applications folder.
2. Open the app from Launchpad or Applications.
3. First launch installs a local Python environment (about 1 minute).
4. The app opens in its own native macOS window.

Logs:    ~/Library/Application Support/Config Wizard/logs/launch.log
Install: ~/Library/Application Support/Config Wizard/app
EOF

# Size the disk image with a small buffer.
src_kb="$(du -sk "$DMG_ROOT" | awk '{print $1}')"
size_mb="$(( (src_kb + 1023) / 1024 + 128 ))"
(( size_mb < 256 )) && size_mb=256

hdiutil create \
  -volname "$VOL_NAME" \
  -size "${size_mb}m" \
  -srcfolder "$DMG_ROOT" \
  -ov \
  -format UDRW \
  "$RW_DMG_PATH" >/dev/null

hdiutil attach -readwrite -noverify -noautoopen "$RW_DMG_PATH" \
  -mountpoint "$MOUNT_POINT" >/dev/null

# Lay out a friendly Finder window inside the DMG.
osascript <<OSA
tell application "Finder"
  tell disk "$(basename "$MOUNT_POINT")"
    open
    set current view of container window to icon view
    set toolbar visible of container window to false
    set statusbar visible of container window to false
    set bounds of container window to {120, 120, 880, 520}
    set theViewOptions to the icon view options of container window
    set arrangement of theViewOptions to not arranged
    set icon size of theViewOptions to 128
    set text size of theViewOptions to 14
    set position of item "Config Wizard.app" of container window to {200, 200}
    set position of item "Applications" of container window to {560, 200}
    set position of item "README.txt" of container window to {380, 360}
    close
    open
    update without registering applications
    delay 1
  end tell
end tell
OSA

sync
hdiutil detach "$MOUNT_POINT" >/dev/null

hdiutil convert "$RW_DMG_PATH" -format UDZO -imagekey zlib-level=9 \
  -o "$DMG_PATH" >/dev/null
rm -f "$RW_DMG_PATH"

if [[ -n "${CONFIG_WIZARD_CODESIGN_IDENTITY:-}" ]]; then
  codesign --force --timestamp --sign "$CONFIG_WIZARD_CODESIGN_IDENTITY" "$DMG_PATH"
fi

if [[ -n "${CONFIG_WIZARD_NOTARY_PROFILE:-}" ]]; then
  echo "Submitting for notarization with profile: $CONFIG_WIZARD_NOTARY_PROFILE"
  xcrun notarytool submit "$DMG_PATH" \
    --keychain-profile "$CONFIG_WIZARD_NOTARY_PROFILE" --wait
  xcrun stapler staple "$APP_PATH"
  xcrun stapler staple "$DMG_PATH"
fi

rm -rf "$DMG_ROOT" "$MOUNT_POINT"

echo ""
echo "Built DMG: $DMG_PATH"
echo "Size:      $(du -h "$DMG_PATH" | awk '{print $1}')"
