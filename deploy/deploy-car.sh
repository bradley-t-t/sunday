#!/bin/sh
# Runs on the Pi from the repo top (ops/voice-autodeploy.sh). Never touches venv/, state/ or
# car-gateway.log in ~/sunday-car. Exits non-zero only when a copy failed.
DEST=$HOME/sunday-car
restart=
failed=
for f in $(git ls-files car | sed 's|^car/||'); do
  case $f in *.py|requirements.txt) ;; *) continue ;; esac
  cmp -s "car/$f" "$DEST/$f" && continue
  mkdir -p "$DEST/$(dirname "$f")" && cp "car/$f" "$DEST/$f" \
    || { echo "$(date -Is) car: copy of $f failed"; failed=1; continue; }
  echo "$(date -Is) car: updated $f"
  case $f in *.py) restart=1 ;; esac
done
# The chat engine the gateway runs, which the desktop app shares. It is started
# fresh for each message, so a new copy needs no restart.
for f in $(git ls-files popup/services/chats popup/constants/prompts); do
  case $f in */LocalChatService.js|*/ChatHostService.js|*/ChatLinkService.js) continue ;; esac
  cmp -s "$f" "$DEST/$f" && continue
  mkdir -p "$DEST/$(dirname "$f")" && cp "$f" "$DEST/$f" \
    || { echo "$(date -Is) car: copy of $f failed"; failed=1; continue; }
  echo "$(date -Is) car: updated $f"
done
# Code files under services/ and utils/ that the repo no longer has, then the folders left with nothing but __pycache__.
tracked=$(git ls-files car | sed 's|^car/||')
for d in services utils; do
  [ -d "$DEST/$d" ] || continue
  for p in $(cd "$DEST" && find "$d" -name __pycache__ -prune -o -name '*.py' -print); do
    printf '%s\n' "$tracked" | grep -qxF "$p" && continue
    rm -f "$DEST/$p" && echo "$(date -Is) car: removed old $p" && restart=1
  done
  for p in $(cd "$DEST" && find "$d" -mindepth 1 -depth -type d ! -name __pycache__); do
    [ -z "$(ls -A "$DEST/$p" | grep -vx __pycache__)" ] || continue
    rm -rf "$DEST/$p" && echo "$(date -Is) car: removed empty $p/" && restart=1
  done
done
# The systemd unit, filled in for this user and home, installed when it differs.
unit=$(mktemp)
sed -e "s|@USER@|$(id -un)|g" -e "s|@HOME@|$HOME|g" deploy/sunday-car.service > "$unit"
if ! cmp -s "$unit" /etc/systemd/system/sunday-car.service; then
  sudo install -m644 "$unit" /etc/systemd/system/sunday-car.service && sudo systemctl daemon-reload \
    && echo "$(date -Is) car: installed sunday-car.service" && restart=1
fi
rm -f "$unit"
if [ -n "$restart" ]; then
  sudo systemctl restart sunday-car; echo "$(date -Is) car: sunday-car restarted ($(systemctl is-active sunday-car))"
fi
[ -z "$failed" ]
