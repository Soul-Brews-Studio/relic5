#!/bin/zsh
# Build Ammi.app (menu bar, no Dock icon) from the SwiftPM release build:  zsh tray/make_app.sh [folder to put it in]
# Its version is relic5's own (pyproject.toml, written as the CLI writes it), its icon is drawn by the app.
# Signed ad hoc: it runs on the Mac that built it. docs/TRAY.md says how it gets to another one.
set -euo pipefail
cd "${0:A:h}"
OUT="${1:-$PWD}"
swift build -c release --product Ammi
BIN="$(swift build -c release --show-bin-path)/Ammi"
VERSION="${APP_VERSION:-$(sed -n 's/^version = "\(.*\)"/\1/p' ../pyproject.toml | sed -E 's/a([0-9]+)$/-alpha.\1/')}"
WORK="$(mktemp -d)"; trap 'rm -r "$WORK"' EXIT
APP="$WORK/Ammi.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/Ammi"
"$BIN" --icon "$WORK/AppIcon.iconset"
iconutil -c icns -o "$APP/Contents/Resources/AppIcon.icns" "$WORK/AppIcon.iconset"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Ammi</string>
  <key>CFBundleIdentifier</key><string>studio.soulbrews.ammi</string>
  <key>CFBundleExecutable</key><string>Ammi</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$(git rev-list --count HEAD 2>/dev/null || echo 1)</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>LSUIElement</key><true/>
  <!-- "Sign in with this Mac" on the hub's sign-in page: ammi://open?next=<a page of the hub> -->
  <key>CFBundleURLTypes</key><array><dict>
    <key>CFBundleURLName</key><string>studio.soulbrews.ammi</string>
    <key>CFBundleURLSchemes</key><array><string>ammi</string></array>
  </dict></array>
  <key>NSHumanReadableCopyright</key><string>relic5, AGPL-3.0-only</string>
  <!-- a hub may answer on plain http: on this Mac itself, or inside a tailnet, which encrypts what goes over it -->
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsArbitraryLoads</key><true/></dict>
</dict></plist>
PLIST
codesign --force --sign - "$APP" 2>/dev/null
codesign --verify --strict "$APP"
mkdir -p "$OUT"
# the one that is there goes to the side, and only when the new one is ready
[ ! -e "$OUT/Ammi.app" ] || mv "$OUT/Ammi.app" "$WORK/old.app"
mv "$APP" "$OUT/Ammi.app"
echo "built $OUT/Ammi.app  $VERSION"
