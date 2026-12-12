#!/bin/zsh
# Signing needs the logged-in session's keychain, so over SSH run this through
# scripts/gui-run.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
export PATH=/opt/homebrew/bin:$PATH
# A paired phone that is off the network still lists, as unavailable, and an install to it fails.
DEVICE="${1:-$(xcrun devicectl list devices | awk '/iPhone 17 Pro/ && !/ unavailable / {for (i=1;i<=NF;i++) if ($i ~ /^[0-9A-F-]{36}$/) print $i}' | head -1)}"
[ -n "$DEVICE" ] || { echo "no iPhone found"; exit 1; }
xcodebuild -project Sunday.xcodeproj -scheme Sunday -configuration Debug \
  -destination "generic/platform=iOS" -derivedDataPath build \
  -allowProvisioningUpdates -allowProvisioningDeviceRegistration build | tail -25
APP=build/Build/Products/Debug-iphoneos/Sunday.app
xcrun devicectl device install app --device "$DEVICE" "$APP"
xcrun devicectl device process launch --device "$DEVICE" com.trentontaylor.sunday || true
