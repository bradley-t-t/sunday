#!/bin/zsh
# Signing needs the logged-in session's keychain, so over SSH run this through
# scripts/gui-run.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
export PATH=/opt/homebrew/bin:$PATH
# A paired phone that is off the network still lists, as unavailable, and an install to it fails.
FIND='xcrun devicectl list devices | awk '"'"'/iPhone 17 Pro/ && !/ unavailable / {for (i=1;i<=NF;i++) if ($i ~ /^[0-9A-F-]{36}$/) print $i}'"'"' | head -1'
# The phone may be paired only with the MacBook, whose signing identity is not kept current. The
# build is always signed here, and only the install goes to the Mac the phone is paired with.
PHONE_MAC=trenton-mac
VIA=
DEVICE="${1:-$(eval "$FIND")}"
if [ -z "$DEVICE" ]; then
  DEVICE=$(ssh -o ConnectTimeout=15 -o BatchMode=yes "$PHONE_MAC" "export PATH=/usr/bin:/bin:/usr/sbin:/sbin; $FIND" 2>/dev/null || true)
  [ -n "$DEVICE" ] && VIA=$PHONE_MAC
fi
[ -n "$DEVICE" ] || { echo "no iPhone found"; exit 1; }
build_app() {
  xcodebuild -project Sunday.xcodeproj -scheme Sunday -configuration Debug \
    -destination "generic/platform=iOS" -derivedDataPath build "$@" build | tail -25
}
# The saved profiles sign the app with no Apple account in Xcode. Asking Apple for new ones needs that
# account, so it is only for when the saved ones no longer work.
build_app || build_app -allowProvisioningUpdates -allowProvisioningDeviceRegistration
APP=build/Build/Products/Debug-iphoneos/Sunday.app
if [ -z "$VIA" ]; then
  xcrun devicectl device install app --device "$DEVICE" "$APP"
  xcrun devicectl device process launch --device "$DEVICE" com.trentontaylor.sunday || true
  exit 0
fi
echo "the iPhone is paired with $VIA, so the app built here is installed from there"
REMOTE=$(ssh -o ConnectTimeout=15 -o BatchMode=yes "$VIA" 'mktemp -d /tmp/sunday-app.XXXXXX')
tar -C "$(dirname "$APP")" -cf - Sunday.app | ssh -o BatchMode=yes "$VIA" "tar -C $REMOTE -xf -"
ssh -o BatchMode=yes "$VIA" "export PATH=/usr/bin:/bin:/usr/sbin:/sbin
trap 'rm -rf $REMOTE' EXIT
xcrun devicectl device install app --device $DEVICE $REMOTE/Sunday.app || exit 1
xcrun devicectl device process launch --device $DEVICE com.trentontaylor.sunday || true"
