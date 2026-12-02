#!/bin/sh
# Install the car gateway (car/) into ~/sunday-car on the Pi, at the same paths as in the repo.
# Run on the Pi from the repo top by ops/voice-autodeploy.sh; no ssh. Copies each tracked *.py,
# requirements.txt and README.md that changed, removes the old flat files, and restarts sunday-car
# when its code changed. venv/, state/ and car-gateway.log there are never touched.
# Exits non-zero only when a copy failed.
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
# The old flat layout, before car/ moved into services/.
for f in briefing.py car_common.py home_feed.py truck.py; do
  [ -f "$DEST/$f" ] || continue
  rm -f "$DEST/$f" && echo "$(date -Is) car: removed old $f" && restart=1
done
if [ -n "$restart" ]; then
  sudo systemctl restart sunday-car; echo "$(date -Is) car: sunday-car restarted ($(systemctl is-active sunday-car))"
fi
[ -z "$failed" ]
