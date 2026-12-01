#!/bin/sh
# Build step: puts the Pi's phone key in the app bundle as PhoneKey, so a fresh install
# already has it (the app copies it into the Keychain on first run). Only the built app
# carries it; nothing is written into the repo. Set SUNDAY_PHONE_KEY to skip the Pi.
# A build that can't reach the Pi still succeeds; the key must come from a build that can reach the Pi.
set -e
[ -n "$TARGET_BUILD_DIR" ] || { echo "run this from the Xcode build"; exit 0; }
DIR="$TARGET_BUILD_DIR/$UNLOCALIZED_RESOURCES_FOLDER_PATH"
OUT="$DIR/PhoneKey"
mkdir -p "$DIR"
KEY="${SUNDAY_PHONE_KEY:-}"
if [ -z "$KEY" ]; then
  KEY=$(ssh -o BatchMode=yes -o ConnectTimeout=10 sunday 'cat ~/voice-assistant/data/phone_key' 2>/dev/null | tr -d '\r\n' || true)
fi
if [ -z "$KEY" ]; then
  echo "warning: couldn't read the phone key from the Pi; build again when the Pi is reachable"
  [ -f "$OUT" ] || : > "$OUT"
  exit 0
fi
printf '%s' "$KEY" > "$OUT"
