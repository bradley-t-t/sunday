#!/usr/bin/env bash
# Renders the app with sample data in headless Chrome, with no Core or sign-in needed. Set CHROME
# if the browser isn't found. The popup is 400 wide (680 with details) and at most 640 tall.
set -euo pipefail
H=$(cd "$(dirname "$0")" && pwd)
P=$(cd "$H/../../popup" && pwd)
V="$P/views/popups"
OUT="$H/out"
mkdir -p "$OUT"
if [ -z "${CHROME:-}" ]; then
  for c in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" chromium-browser chromium google-chrome; do
    if [ -x "$c" ] || command -v "$c" >/dev/null 2>&1; then CHROME=$c; break; fi
  done
fi
[ -n "${CHROME:-}" ] || { echo "no Chrome or Chromium here: set CHROME" >&2; exit 1; }
sed -e '/Content-Security-Policy/d' \
    -e "s#href=\"../../styles/app.css\"#href=\"file://$P/styles/app.css\"#" \
    -e "s#<script src=\"../../components/drawings/DrawingParts.js\"></script>#<script src=\"file://$P/components/drawings/DrawingParts.js\"></script>#" \
    -e "s#<script src=\"PopupView.js\"></script>#<script src=\"file://$H/mock.js\"></script><script src=\"file://$V/PopupView.js\"></script>#" \
    -e "s#<script src=\"\(\.\./[a-z]*/[A-Za-z]*View\.js\)\"></script>#<script src=\"file://$V/\1\"></script>#" \
    -e "s#<script src=\"parts/PopupStart.js\"></script>#<script src=\"file://$V/parts/PopupStart.js\"></script><script src=\"file://$H/after.js\"></script>#" \
    "$V/PopupView.html" > "$OUT/harness.html"
THEME=${5:-dark}
# Dark is forced, not assumed: Chromium on a machine with no desktop starts light. Light needs
# nothing here; after.js drops the stylesheet's dark rules.
DARK=()
[ "$THEME" = dark ] && DARK=(--force-dark-mode)
PROFILE=$(mktemp -d)
trap 'rm -rf "$PROFILE"' EXIT
"$CHROME" --headless=new ${DARK[@]+"${DARK[@]}"} --disable-gpu --hide-scrollbars --no-first-run --no-default-browser-check \
  --user-data-dir="$PROFILE" --allow-file-access-from-files --window-size="$3,$4" --virtual-time-budget=4000 \
  --screenshot="$OUT/$1.png" "file://$OUT/harness.html?$2&theme=$THEME" >"$OUT/$1.chrome.log" 2>&1 || true
[ -s "$OUT/$1.png" ] || { echo "nothing rendered for $1 (see $OUT/$1.chrome.log)" >&2; exit 1; }
echo "$OUT/$1.png"
