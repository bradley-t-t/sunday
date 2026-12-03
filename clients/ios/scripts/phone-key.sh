#!/bin/sh
# Puts the Pi's phone key in the built app only, never the repo. SUNDAY_PHONE_KEY skips the Pi;
# if the Pi can't be reached, the build still succeeds and keeps the last key.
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
