#!/bin/sh
# Install the car gateway (car/) into ~/sunday-car on the Pi, at the same paths as in the repo.
# Run on the Pi from the repo top by ops/voice-autodeploy.sh; no ssh. Copies each tracked *.py,
# requirements.txt and README.md that changed; removes files from older layouts (the old flat
# files, car_gateway.py, routine.py, and any *.py under services/ and utils/ the repo no longer
# has) and the folders they leave empty; installs deploy/sunday-car.service when it changed;
# points the crontab at CarRoutine.py; and restarts sunday-car when any of that changed it.
# venv/, state/ and car-gateway.log there are never touched. Exits non-zero only when a copy failed.
DEST=$HOME/sunday-car
restart=
failed=
for f in $(git ls-files car | sed 's|^car/||'); do
  case $f in *.py|requirements.txt|README.md) ;; *) continue ;; esac
  cmp -s "car/$f" "$DEST/$f" && continue
  mkdir -p "$DEST/$(dirname "$f")" && cp "car/$f" "$DEST/$f" \
    || { echo "$(date -Is) car: copy of $f failed"; failed=1; continue; }
  echo "$(date -Is) car: updated $f"
  case $f in *.py) restart=1 ;; esac
done
# The old flat layout, before car/ moved into services/, and the names before CarGateway.py.
for f in briefing.py car_common.py home_feed.py truck.py car_gateway.py routine.py; do
  [ -f "$DEST/$f" ] || continue
  rm -f "$DEST/$f" && echo "$(date -Is) car: removed old $f" && restart=1
done
# Code files under services/ and utils/ that the repo no longer has (services/cars/carHelpers.py,
# services/home_feeds/HomeFeedService.py), then the folders left with nothing but __pycache__.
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
# The crontab's truck routine runs, moved from routine.py to CarRoutine.py.
if crontab -l 2>/dev/null | grep -q 'sunday-car/routine\.py'; then
  crontab -l | sed 's|sunday-car/routine\.py|sunday-car/CarRoutine.py|g' | crontab - \
    && echo "$(date -Is) car: crontab now runs CarRoutine.py"
fi
if [ -n "$restart" ]; then
  sudo systemctl restart sunday-car; echo "$(date -Is) car: sunday-car restarted ($(systemctl is-active sunday-car))"
fi
[ -z "$failed" ]
