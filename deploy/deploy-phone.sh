#!/bin/sh
# Runs on the Pi from the repo top (ops/voice-autodeploy.sh). Never touches venv/, state/ or
# car-gateway.log in ~/sunday-phone. Exits non-zero only when a copy failed.
DEST=$HOME/sunday-phone
OLD=$HOME/sunday-car
restart=
failed=
# The gateway was installed as ~/sunday-car and sunday-car.service before it was named for the phone.
# Move that install across once, venv/, state/ and the log with it, so the two never run side by side
# on the gateway's one port and no second copy is left.
if [ -d "$OLD" ] && [ ! -e "$DEST" ]; then
  sudo systemctl stop sunday-car 2>/dev/null
  mv "$OLD" "$DEST" && rm -f "$DEST/sunday-car.service" "$HOME/voice-assistant/data/car-deployed.sha" && echo "$(date -Is) phone: moved $OLD to $DEST" && restart=1 \
    || { echo "$(date -Is) phone: moving $OLD to $DEST failed"; exit 1; }
fi
# The start-up files go last: the voice server loads CarGateway.py itself, and one copied before the
# modules it imports would not load.
for f in $({ git ls-files 'phone/*/*'; git ls-files ':(glob)phone/*'; } | sed 's|^phone/||'); do
  case $f in *.py|requirements.txt) ;; *) continue ;; esac
  cmp -s "phone/$f" "$DEST/$f" && continue
  mkdir -p "$DEST/$(dirname "$f")" && cp "phone/$f" "$DEST/$f" \
    || { echo "$(date -Is) phone: copy of $f failed"; failed=1; continue; }
  echo "$(date -Is) phone: updated $f"
  case $f in *.py) restart=1 ;; esac
done
# The chat engine the gateway runs, which the desktop app shares. It is started
# fresh for each message, so a new copy needs no restart.
for f in $(git ls-files popup/services/chats popup/constants/prompts); do
  case $f in */LocalChatService.js|*/ChatHostService.js|*/ChatLinkService.js) continue ;; esac
  cmp -s "$f" "$DEST/$f" && continue
  mkdir -p "$DEST/$(dirname "$f")" && cp "$f" "$DEST/$f" \
    || { echo "$(date -Is) phone: copy of $f failed"; failed=1; continue; }
  echo "$(date -Is) phone: updated $f"
done
# Code files under constants/, services/ and utils/ that the repo no longer has, then the folders left with nothing but __pycache__.
tracked=$(git ls-files phone | sed 's|^phone/||')
for d in constants services utils; do
  [ -d "$DEST/$d" ] || continue
  for p in $(cd "$DEST" && find "$d" -name __pycache__ -prune -o -name '*.py' -print); do
    printf '%s\n' "$tracked" | grep -qxF "$p" && continue
    rm -f "$DEST/$p" && echo "$(date -Is) phone: removed old $p" && restart=1
  done
  for p in $(cd "$DEST" && find "$d" -mindepth 1 -depth -type d ! -name __pycache__); do
    [ -z "$(ls -A "$DEST/$p" | grep -vx __pycache__)" ] || continue
    rm -rf "$DEST/$p" && echo "$(date -Is) phone: removed empty $p/" && restart=1
  done
done
# The systemd unit, filled in for this user and home, installed when it differs.
unit=$(mktemp)
sed -e "s|@USER@|$(id -un)|g" -e "s|@HOME@|$HOME|g" deploy/sunday-phone.service > "$unit"
if ! cmp -s "$unit" /etc/systemd/system/sunday-phone.service; then
  sudo install -m644 "$unit" /etc/systemd/system/sunday-phone.service && sudo systemctl daemon-reload \
    && echo "$(date -Is) phone: installed sunday-phone.service" && restart=1
fi
rm -f "$unit"
systemctl is-enabled --quiet sunday-phone 2>/dev/null || { sudo systemctl enable sunday-phone && restart=1; }
if [ -f /etc/systemd/system/sunday-car.service ]; then
  sudo systemctl disable --now sunday-car 2>/dev/null
  sudo rm -f /etc/systemd/system/sunday-car.service && sudo systemctl daemon-reload \
    && echo "$(date -Is) phone: removed sunday-car.service" && restart=1
fi
if [ -n "$restart" ]; then
  sudo systemctl restart sunday-phone; echo "$(date -Is) phone: sunday-phone restarted ($(systemctl is-active sunday-phone))"
fi
[ -z "$failed" ]
