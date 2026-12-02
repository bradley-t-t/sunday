#!/bin/zsh
# Builds Sunday, signs it with team 4M6Q8K6369 and installs it on the iPhone.
#   scripts/install.sh [device-udid]
# Signing needs the logged-in session's keychain, so over SSH run it with scripts/gui-run.sh.
# The build step scripts/phone-key.sh puts the Pi's phone key in the app.
set -euo pipefail
cd "$(dirname "$0")/.."
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
export PATH=/opt/homebrew/bin:$PATH
DEVICE="${1:-$(xcrun devicectl list devices 2>/dev/null | awk '/iPhone 17 Pro/ {for (i=1;i<=NF;i++) if ($i ~ /^[0-9A-F-]{36}$/) print $i}' | head -1)}"
[ -n "$DEVICE" ] || { echo "no iPhone found"; exit 1; }
xcodebuild -project Sunday.xcodeproj -scheme Sunday -configuration Debug \
  -destination "generic/platform=iOS" -derivedDataPath build \
  -allowProvisioningUpdates -allowProvisioningDeviceRegistration build | tail -25
APP=build/Build/Products/Debug-iphoneos/Sunday.app
xcrun devicectl device install app --device "$DEVICE" "$APP"
xcrun devicectl device process launch --device "$DEVICE" com.trentontaylor.sunday || true
