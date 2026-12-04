#!/usr/bin/env bash
# The Reactor in headless Chrome, with no Core needed. Set CHROME if the browser isn't found.
#   shot.sh <name> light|dark   every circumstance and its mark, as a picture; prints its path
#   shot.sh jumps               how smoothly each circumstance turns into each other one; fails over LIMIT
set -euo pipefail
LIMIT=6        # of 255, in four ten-thousandths of a second; a cut measures far more
H=$(cd "$(dirname "$0")" && pwd)
OUT="$H/out"
mkdir -p "$OUT"
if [ -z "${CHROME:-}" ]; then
  for c in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" chromium-browser chromium google-chrome; do
    if [ -x "$c" ] || command -v "$c" >/dev/null 2>&1; then CHROME=$c; break; fi
  done
fi
[ -n "${CHROME:-}" ] || { echo "no Chrome or Chromium here: set CHROME" >&2; exit 1; }
PROFILE=$(mktemp -d)
trap 'rm -rf "$PROFILE"' EXIT
browser() {
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars --no-first-run --no-default-browser-check \
    --user-data-dir="$PROFILE" --allow-file-access-from-files "$@"
}
if [ "$1" = jumps ]; then
  LINE=$(browser --timeout=900000 --dump-dom "file://$H/preview.html?jumps" 2>"$OUT/jumps.log" | grep -o 'JUMPS [^<]* END' | head -1)
  [ -n "$LINE" ] || { echo "the changes could not be measured (see $OUT/jumps.log)" >&2; exit 1; }
  echo "${LINE% END}" | sed 's/^JUMPS //'
  awk -v v="$(awk '{print $2}' <<< "$LINE")" -v l="$LIMIT" 'BEGIN { exit !(v <= l) }'
  exit
fi
browser --window-size=1240,760 --virtual-time-budget=4000 --screenshot="$OUT/$1.png" \
  "file://$H/preview.html?theme=${2:-dark}" >"$OUT/$1.log" 2>&1 || true
[ -s "$OUT/$1.png" ] || { echo "nothing rendered for $1 (see $OUT/$1.log)" >&2; exit 1; }
echo "$OUT/$1.png"
