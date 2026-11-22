#!/usr/bin/env bash
# Build Lapwing.app (menu bar wrapper around the Python agent) and install it to ~/Applications.
#
#   ./build.sh            build + sign (first "Apple Development" identity, else ad-hoc) + install
#   DP_SIGN_ID=- ./build.sh   force ad-hoc signing
#
# A stable signing identity matters: macOS keys permission grants (Screen Recording, Automation)
# to the app's signature, so ad-hoc builds lose those grants on every rebuild.
set -euo pipefail
cd "$(dirname "$0")"

DESKTOP_DIR="$(cd .. && pwd)"
AGENT="$DESKTOP_DIR/.venv/bin/lapwing"
APP="build/Lapwing.app"
DEST="$HOME/Applications/Lapwing.app"

[ -x "$AGENT" ] || { echo "agent not found at $AGENT (run make desktop-install)"; exit 1; }

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"  # made by design/icon/render_icons.swift
swiftc -O -target "$(uname -m)-apple-macos13.0" main.swift -o "$APP/Contents/MacOS/Lapwing"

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
	<key>CFBundleShortVersionString</key><string>0.1.0</string>
	<key>CFBundleVersion</key><string>1</string>
	<key>LSMinimumSystemVersion</key><string>13.0</string>
	<key>LSUIElement</key><true/>
	<key>NSAppleEventsUsageDescription</key>
	<string>Lapwing runs commands you approve on your phone, some of which control other apps.</string>
	<key>DPAgentPath</key><string>$AGENT</string>
</dict>
</plist>
PLIST

SIGN_ID="${DP_SIGN_ID:-$(security find-identity -v -p codesigning | awk -F'"' '/Apple Development/{print $2; exit}')}"
SIGN_ID="${SIGN_ID:--}"
codesign --force --sign "$SIGN_ID" "$APP"
echo "signed with: $SIGN_ID"

mkdir -p "$HOME/Applications"
if pgrep -xq Lapwing; then pkill -TERM -x Lapwing || true; sleep 4; fi  # app stops its agent on SIGTERM
# renamed from DeskPilot: stop and remove the old app so only one copy runs
if pgrep -xq DeskPilot; then pkill -TERM -x DeskPilot || true; sleep 4; fi
rm -rf "$HOME/Applications/DeskPilot.app"
rm -rf "$DEST"
cp -R "$APP" "$DEST"
echo "installed: $DEST"
