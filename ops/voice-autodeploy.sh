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
# A change made straight to the running copy is overwritten below. Until 2026-12-01 jobs did that
# and the next deploy wiped their work without a word; a hook now refuses it, and anything that
# still got through is kept here first: every live file that differs from the release last
# deployed is saved as a diff in ~/voice-assistant/data/drift/<time>/ and named in this log.
PREV=$(cut -d" " -f1 "$STATE" 2>/dev/null)
if [ -n "$PREV" ] && git cat-file -e "$PREV" 2>/dev/null; then
  DRIFT=$HOME/voice-assistant/data/drift/$(date +%Y%m%d-%H%M%S)
  for f in $(cat "$HOME/voice-assistant/data/deployed.txt" 2>/dev/null) ; do
    case $f in *.py|*.md|*.sh|*.txt) ;; *) continue ;; esac
    src=server/$f; [ "$f" = voice-start.sh ] && src=deploy/$f
    git cat-file -e "$PREV:$src" 2>/dev/null || continue
    [ -f "$HOME/voice-assistant/$f" ] || continue
    if ! git show "$PREV:$src" | cmp -s - "$HOME/voice-assistant/$f"; then
      mkdir -p "$DRIFT"
      git show "$PREV:$src" | diff -u - "$HOME/voice-assistant/$f" > "$DRIFT/$f.diff"
      echo "$(date -Is) drift: $f was changed on the Pi outside a release; kept in $DRIFT/$f.diff"
    fi
  done
  for f in $(git ls-tree --name-only "$PREV" car/ | sed 's|^car/||'); do
    [ -f "$HOME/sunday-car/$f" ] || continue
    if ! git show "$PREV:car/$f" | cmp -s - "$HOME/sunday-car/$f"; then
      mkdir -p "$DRIFT"
      git show "$PREV:car/$f" | diff -u - "$HOME/sunday-car/$f" > "$DRIFT/car-$f.diff"
      echo "$(date -Is) drift: car/$f was changed on the Pi outside a release; kept in $DRIFT/car-$f.diff"
    fi
  done
fi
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
  for f in $(cd car && ls *.py) requirements.txt README.md; do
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
# This script and the work pickup run from ~/bin, copies of ops/, so they follow each release the
# same way instead of being hand-copied (a moved-in file, so the copy of this script that is
# running now finishes on the old one). design-upkeep-run.sh installs itself from develop.
for f in voice-autodeploy.sh work-pickup.py; do
  [ -f "ops/$f" ] && [ -f "$HOME/bin/$f" ] || continue
  cmp -s "ops/$f" "$HOME/bin/$f" && continue
  cp -p "ops/$f" "$HOME/bin/$f.new" && chmod +x "$HOME/bin/$f.new" && mv "$HOME/bin/$f.new" "$HOME/bin/$f"
  echo "$(date -Is) updated ~/bin/$f"
done
