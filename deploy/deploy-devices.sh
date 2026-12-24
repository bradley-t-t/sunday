#!/bin/sh
# Runs on the Pi from the repo top (ops/voice-autodeploy.sh). Copies devices/ into ~/sunday-devices
# at the same paths and keeps its venv on devices/requirements.txt. Never touches venv/, state/ or
# devices.log there, and restarts the sunday-devices service when code changed. Exits non-zero only
# when a copy or the install failed.
DEST=$HOME/sunday-devices
failed=
restart=
tracked=$(git ls-files devices | sed 's|^devices/||')
# Files DEST does not have go first, so nothing already there names one that has not landed.
missing=
for f in $tracked; do
  [ -e "$DEST/$f" ] || missing="$missing $f"
done
for f in $missing $tracked; do
  cmp -s "devices/$f" "$DEST/$f" && continue
  mkdir -p "$DEST/$(dirname "$f")" && cp "devices/$f" "$DEST/$f" \
    || { echo "$(date -Is) devices: copy of $f failed"; failed=1; continue; }
  echo "$(date -Is) devices: updated $f"
  restart=1
done
# Code the repo no longer has, then folders left with nothing but __pycache__.
for d in services utils constants; do
  [ -d "$DEST/$d" ] || continue
  for p in $(cd "$DEST" && find "$d" -name __pycache__ -prune -o -type f -print); do
    printf '%s\n' "$tracked" | grep -qxF "$p" && continue
    rm -f "$DEST/$p" && echo "$(date -Is) devices: removed old $p" && restart=1
  done
  for p in $(cd "$DEST" && find "$d" -mindepth 1 -depth -type d ! -name __pycache__); do
    [ -z "$(ls -A "$DEST/$p" | grep -vx __pycache__)" ] || continue
    rm -rf "$DEST/$p" && echo "$(date -Is) devices: removed empty $p/"
  done
done
# The venv, rebuilt from requirements.txt when it changes.
[ -x "$DEST/venv/bin/python" ] || python3 -m venv "$DEST/venv" || { echo "$(date -Is) devices: venv failed"; exit 1; }
if ! cmp -s devices/requirements.txt "$DEST/venv/requirements.txt"; then
  "$DEST/venv/bin/pip" -q install -r devices/requirements.txt \
    && cp devices/requirements.txt "$DEST/venv/requirements.txt" && echo "$(date -Is) devices: installed requirements" && restart=1 \
    || { echo "$(date -Is) devices: pip install failed"; failed=1; }
fi
mkdir -p "$DEST/state"
# The systemd unit, filled in for this user and home, installed and enabled when it differs.
unit=$(mktemp)
sed -e "s|@USER@|$(id -un)|g" -e "s|@HOME@|$HOME|g" deploy/sunday-devices.service > "$unit"
if ! cmp -s "$unit" /etc/systemd/system/sunday-devices.service; then
  sudo install -m644 "$unit" /etc/systemd/system/sunday-devices.service && sudo systemctl daemon-reload \
    && sudo systemctl enable -q sunday-devices && echo "$(date -Is) devices: installed sunday-devices.service" && restart=1 \
    || { echo "$(date -Is) devices: installing sunday-devices.service failed"; failed=1; }
fi
rm -f "$unit"
if [ -n "$restart" ]; then
  sudo systemctl restart sunday-devices; echo "$(date -Is) devices: sunday-devices restarted ($(systemctl is-active sunday-devices))"
fi
[ -z "$failed" ]
