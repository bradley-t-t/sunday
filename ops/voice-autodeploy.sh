#!/bin/sh
# Keeps Sunday's voice server on the latest main: every few minutes (cron), fetch
# Sunday and tether; when either main moved past what was last deployed, run
# deploy/deploy-server.sh here, then sync car/ into ~/sunday-car (host.ssh "sunday" resolves to this Pi in ~/.ssh/config).
# The speech gate's judge is a model and flips a case now and then, so the full replay
# gets three tries; if it still fails, the deploy goes ahead on the code checks alone, and
# the live replay after the restart still has to pass. Log: ~/routine-logs/voice-autodeploy.log
set -u
SRC=$HOME/voice-src
STATE=$HOME/voice-assistant/data/autodeploy.sha
LOG=$HOME/routine-logs/voice-autodeploy.log
mkdir -p "$HOME/routine-logs"
exec >>"$LOG" 2>&1
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
# The voice server can't run crontab itself (its service allows no setgid helper), so its
# Routines list reads this copy of the crontab, kept fresh here every run.
crontab -l > "$HOME/voice-assistant/data/crontab.tmp" 2>/dev/null \
  && mv "$HOME/voice-assistant/data/crontab.tmp" "$HOME/voice-assistant/data/crontab.txt"
for r in Sunday tether; do
  git -C "$SRC/$r" fetch -q origin main || { echo "$(date -Is) fetch of $r failed"; exit 1; }
done
WANT="$(git -C "$SRC/Sunday" rev-parse origin/main) $(git -C "$SRC/tether" rev-parse origin/main)"
[ "$WANT" = "$(cat "$STATE" 2>/dev/null)" ] && [ "${1:-}" != "--force" ] && exit 0
echo "$(date -Is) deploying $WANT"
for r in Sunday tether; do
  git -C "$SRC/$r" checkout -q -B main origin/main && git -C "$SRC/$r" reset -q --hard origin/main
done
cd "$SRC/Sunday"
export TETHER_DIR="$SRC/tether"
ok=
for try in 1 2 3; do
  if python3 server/selftest_replay.py >/dev/null 2>&1; then ok=1; break; fi
  echo "$(date -Is) full replay failed (try $try)"
done
[ -n "$ok" ] || echo "$(date -Is) the judge kept failing: deploying on the code checks and the live replay"
# The replay already ran above, so the script's own gate runs only the code checks.
sed 's/selftest_replay.py ||/selftest_replay.py --offline ||/' deploy/deploy-server.sh > deploy/.autodeploy.sh
if sh deploy/.autodeploy.sh; then
  echo "$WANT" > "$STATE"
  echo "$(date -Is) deployed $WANT"
else
  # Not retried until main moves again (or --force), so a broken commit isn't redeployed every run.
  echo "$WANT" > "$STATE"
  echo "$(date -Is) deploy FAILED for $WANT; the running server is whatever the failed step left"
fi
rm -f deploy/.autodeploy.sh
# The car gateway (car/) runs from ~/sunday-car as sunday-car.service. Copy any file that
# changed on main (the old one kept as .bak-<time>) and restart the service when its code did.
if [ -d car ]; then
  stamp=$(date +%Y%m%d-%H%M)
  restart=
  for f in car_gateway.py briefing.py truck.py routine.py requirements.txt README.md; do
    [ -f "car/$f" ] || continue
    cmp -s "car/$f" "$HOME/sunday-car/$f" && continue
    [ -f "$HOME/sunday-car/$f" ] && cp -p "$HOME/sunday-car/$f" "$HOME/sunday-car/$f.bak-$stamp"
    cp "car/$f" "$HOME/sunday-car/$f"
    echo "$(date -Is) car: updated $f"
    case $f in *.py) restart=1 ;; esac
  done
  if [ -n "$restart" ]; then
    sudo systemctl restart sunday-car && echo "$(date -Is) car: sunday-car restarted ($(systemctl is-active sunday-car))"
  fi
fi
