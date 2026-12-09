#!/usr/bin/env bash
# Build the downloadable Mac app: dist/Lapwing.app with its own agent (PyInstaller) and panel (Electron),
# and output/Lapwing-<version>.dmg. Apple silicon only (the venv's Python is arm64).
#
#   cd desktop; .venv/bin/pip install -e . pyinstaller; (cd panel && npm install)
#   packaging/macos/build.sh
#
# Signed with the first "Apple Development" identity (else ad-hoc): it isn't notarized, so people open it
# the first time from System Settings > Privacy & Security > Open Anyway.
# (desktop/macos/build.sh is the developer build that runs the checkout's agent instead.)
set -euo pipefail
cd "$(dirname "$0")"
HERE="$(pwd)"
DESKTOP="$(cd ../.. && pwd)"
PY="$DESKTOP/.venv/bin/python"
VERSION="$("$PY" -c "import tomllib;print(tomllib.load(open('$DESKTOP/pyproject.toml','rb'))['project']['version'])")"
ELECTRON="$DESKTOP/panel/node_modules/electron/dist/Electron.app"
[ -d "$ELECTRON" ] || { echo "no Electron: run npm install in $DESKTOP/panel"; exit 1; }
echo "Lapwing $VERSION"

rm -rf build dist output
"$PY" -m PyInstaller --noconfirm --clean --log-level ERROR --distpath dist --workpath build lapwing.spec

APP="dist/Lapwing.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$DESKTOP/macos/AppIcon.icns" "$APP/Contents/Resources/"
swiftc -O -target arm64-apple-macos13.0 "$DESKTOP/macos/main.swift" -o "$APP/Contents/MacOS/Lapwing"
mv dist/agent "$APP/Contents/Resources/agent"

# the panel: Electron with the panel as its app (the executable keeps its name: Electron finds its helpers by it)
PANEL="$APP/Contents/Resources/Lapwing Panel.app"
ditto "$ELECTRON" "$PANEL"
rm -f "$PANEL/Contents/Resources/default_app.asar"
mkdir -p "$PANEL/Contents/Resources/app"
for f in package.json main.js preload.js index.html styles.css renderer.js; do cp "$DESKTOP/panel/$f" "$PANEL/Contents/Resources/app/"; done
cp "$DESKTOP/deskpilot_agent/assets/lapwing.png" "$PANEL/Contents/Resources/app/"
cp "$DESKTOP/macos/AppIcon.icns" "$PANEL/Contents/Resources/electron.icns"
PB=/usr/libexec/PlistBuddy
$PB -c "Set :CFBundleName Lapwing Panel" -c "Set :CFBundleDisplayName Lapwing Panel" \
    -c "Set :CFBundleIdentifier com.jessy521.deskpilot.panel" "$PANEL/Contents/Info.plist"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>CFBundleIdentifier</key><string>com.jessy521.deskpilot.mac</string>
	<key>CFBundleName</key><string>Lapwing</string>
	<key>CFBundleDisplayName</key><string>Lapwing</string>
	<key>CFBundleExecutable</key><string>Lapwing</string>
	<key>CFBundleIconFile</key><string>AppIcon</string>
	<key>CFBundlePackageType</key><string>APPL</string>
	<key>CFBundleShortVersionString</key><string>$VERSION</string>
	<key>CFBundleVersion</key><string>$VERSION</string>
	<key>LSMinimumSystemVersion</key><string>13.0</string>
	<key>LSUIElement</key><true/>
	<key>NSAppleEventsUsageDescription</key>
	<string>Lapwing runs commands you approve on your phone, some of which control other apps.</string>
</dict>
</plist>
PLIST

SIGN_ID="${DP_SIGN_ID:-$(security find-identity -v -p codesigning | awk -F'"' '/Apple Development/{print $2; exit}')}"
SIGN_ID="${SIGN_ID:--}"
codesign --force --deep --sign "$SIGN_ID" "$PANEL"
codesign --force --deep --sign "$SIGN_ID" "$APP"
codesign --verify --deep --strict "$APP"
echo "signed with: $SIGN_ID"

# the disk image: the app and a link to Applications
mkdir -p output dist/dmg
ditto "$APP" dist/dmg/Lapwing.app
ln -s /Applications dist/dmg/Applications
hdiutil create -quiet -volname "Lapwing" -srcfolder dist/dmg -fs HFS+ -format UDZO -ov "output/Lapwing-$VERSION.dmg"
ls -lh "output/Lapwing-$VERSION.dmg"
