#!/bin/sh
# Keeps the Pi on the latest main. Every minute (cron, under flock) it fetches Sunday into
# ~/voice-src/Sunday; when main has moved past the last deploy it runs deploy/deploy-server.sh here
# (host.ssh "sunday" is this Pi) if server/ or deploy/ moved, runs deploy/deploy-car.sh to copy
# changed car/ files into ~/sunday-car, and refreshes its own and the other ops/ jobs' copies in ~/bin. When clients/ios
# moved, the Mac builds main and installs it on the owner's iPhone. --force deploys even when main hasn't moved.
# Log: ~/routine-logs/voice-autodeploy.log
set -u
SRC=$HOME/voice-src
STATE=$HOME/voice-assistant/data/autodeploy.sha
# The release whose server/ is installed under ~/voice-assistant. STATE is only the release last
# tried: it is written even when the deploy failed, so a broken commit isn't redeployed every run.
# That makes STATE the wrong thing to compare the next release or a live file against: after a
# failed deploy, a release that touched no server file would skip the server deploy entirely.
ISTATE=$HOME/voice-assistant/data/server-installed.sha
LOG=$HOME/routine-logs/voice-autodeploy.log
mkdir -p "$HOME/routine-logs"
exec >>"$LOG" 2>&1
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
# Every way out after a failed step prints one line, ROUTINE-STATUS: attention <why>, even for a
# step that only logs and carries on. A clean run prints nothing, so the every-minute log doesn't
# grow. The iPhone install runs in the background, so its failure is left in IOS_FAIL and reported
# by every run until an install goes through.
IOS_FAIL=$HOME/routine-logs/ios-install.failed
WHY=
status() {
  [ -z "$WHY" ] && [ -s "$IOS_FAIL" ] && WHY=$(cat "$IOS_FAIL")
  [ -z "$WHY" ] || echo "ROUTINE-STATUS: attention $WHY"
}
# The voice server can't run crontab itself (its service allows no setgid helper), so its
# Routines list reads this copy, refreshed every run.
crontab -l > "$HOME/voice-assistant/data/crontab.tmp" 2>/dev/null \
  && mv "$HOME/voice-assistant/data/crontab.tmp" "$HOME/voice-assistant/data/crontab.txt"
git -C "$SRC/Sunday" fetch -q origin main || { echo "$(date -Is) fetch of Sunday failed"; WHY="fetch of Sunday failed"; status; exit 1; }
WANT=$(git -C "$SRC/Sunday" rev-parse origin/main)
# The iPhone app: when clients/ios moved since the last install, the Mac builds main and installs
# it (clients/ios/scripts/mac-install-main.sh), in the background under its own lock, tried again
# every run until it goes through.
IOS_STATE=$HOME/voice-assistant/data/ios-installed.sha
IOS_HAD=$(cat "$IOS_STATE" 2>/dev/null)
IOS_NEW=$WANT
if [ "$IOS_HAD" != "$IOS_NEW" ] && { [ -z "$IOS_HAD" ] || ! git -C "$SRC/Sunday" cat-file -e "$IOS_HAD" 2>/dev/null \
     || ! git -C "$SRC/Sunday" diff --quiet "$IOS_HAD" "$IOS_NEW" -- clients/ios; }; then
  ( flock -n 9 || exit 0
    git -C "$SRC/Sunday" show "$IOS_NEW:clients/ios/scripts/mac-install-main.sh" > "$HOME/routine-logs/ios-install.sh"
    [ -s "$HOME/routine-logs/ios-install.sh" ] || { echo "$(date -Is) iPhone app: no mac-install-main.sh at $IOS_NEW"
      echo "iPhone app not installed: main has no mac-install-main.sh" > "$IOS_FAIL"; exit 0; }
    if ssh -o ConnectTimeout=15 -o BatchMode=yes trenton-mac 'zsh -s' < "$HOME/routine-logs/ios-install.sh" \
         > "$HOME/routine-logs/ios-install.log" 2>&1; then
      echo "$IOS_NEW" > "$IOS_STATE"
      rm -f "$IOS_FAIL"
      echo "$(date -Is) iPhone app: main $(echo "$IOS_NEW" | cut -c1-7) installed on his phone"
    else
      echo "$(date -Is) iPhone app: not installed yet (see ~/routine-logs/ios-install.log); tried again next run"
      echo "iPhone app not installed on the phone (see ~/routine-logs/ios-install.log)" > "$IOS_FAIL"
    fi ) 9>"$HOME/routine-logs/ios-install.lock" >> "$LOG" 2>&1 &
elif [ "$IOS_HAD" != "$IOS_NEW" ]; then
  echo "$IOS_NEW" > "$IOS_STATE"      # main moved without touching the app: it's still current
  rm -f "$IOS_FAIL"
fi
# Self-heal for one release: the old copy of this script copied only car/'s top-level files. When
# the car's last deploy isn't $WANT and the checkout is already at $WANT, run deploy-car.sh now.
CAR_STATE=$HOME/voice-assistant/data/car-deployed.sha
if [ "$(cat "$CAR_STATE" 2>/dev/null)" != "$WANT" ] && [ "$(git -C "$SRC/Sunday" rev-parse HEAD 2>/dev/null)" = "$WANT" ] \
   && [ -f "$SRC/Sunday/deploy/deploy-car.sh" ]; then
  (cd "$SRC/Sunday" && sh deploy/deploy-car.sh) && echo "$WANT" > "$CAR_STATE" || WHY="deploy-car.sh failed for $WANT"
fi
if [ "$WANT" = "$(cat "$STATE" 2>/dev/null)" ] && [ "${1:-}" != "--force" ]; then status; exit 0; fi
echo "$(date -Is) deploying $WANT"
git -C "$SRC/Sunday" checkout -q -B main origin/main && git -C "$SRC/Sunday" reset -q --hard origin/main \
  || { echo "$(date -Is) checkout of $WANT failed; tried again next run"; WHY="checkout of $WANT failed"; status; exit 1; }
cd "$SRC/Sunday" || { echo "$(date -Is) no checkout at $SRC/Sunday; tried again next run"; WHY="no checkout at $SRC/Sunday"; status; exit 1; }
# The deploy below overwrites the running copies, so a live file changed outside a release (one
# that differs from the release last deployed) is first kept as a diff in
# ~/voice-assistant/data/drift/<time>/ and named in this log.
keep_drift() {   # path in the repo, the live file, its name in the log, the diff's name
  git show "$PREV:$1" | cmp -s - "$2" && return
  mkdir -p "$DRIFT"
  git show "$PREV:$1" | diff -u - "$2" > "$DRIFT/$4"
  echo "$(date -Is) drift: $3 was changed on the Pi outside a release; kept in $DRIFT/$4"
}
PREV=$(cut -d" " -f1 "$ISTATE" 2>/dev/null)
[ -n "$PREV" ] || PREV=$(cut -d" " -f1 "$STATE" 2>/dev/null)   # before ISTATE was first written
if [ -n "$PREV" ] && git cat-file -e "$PREV" 2>/dev/null; then
  DRIFT=$HOME/voice-assistant/data/drift/$(date +%Y%m%d-%H%M%S)
  for f in $(cat "$HOME/voice-assistant/data/deployed.txt" 2>/dev/null) ; do
    case $f in *.py|*.md|*.sh|*.txt) ;; *) continue ;; esac
    src=server/$f
    git cat-file -e "$PREV:$src" 2>/dev/null || continue
    [ -f "$HOME/voice-assistant/$f" ] || continue
    keep_drift "$src" "$HOME/voice-assistant/$f" "$f" "$(echo "$f" | tr / -).diff"
  done
  for f in $(git ls-tree -r --name-only "$PREV" car/ | sed 's|^car/||'); do
    [ -f "$HOME/sunday-car/$f" ] || continue
    keep_drift "car/$f" "$HOME/sunday-car/$f" "car/$f" "car-$(echo "$f" | tr / -).diff"
  done
fi
# The server is deployed when its code moved (server/ or deploy/), or on --force.
server=1
if [ -n "$PREV" ] && [ "${1:-}" != "--force" ] \
   && git cat-file -e "$PREV" 2>/dev/null && git diff --quiet "$PREV" HEAD -- server deploy; then
  server=
fi
if [ -n "$server" ]; then
  # The deploy gates on the conversation replay's code checks; the model-judged replay runs after it and only
  # reports, since its judge flips a case now and then.
  sed 's/VoiceServer.test.py replay ||/VoiceServer.test.py replay --offline ||/' deploy/deploy-server.sh > deploy/.autodeploy.sh
  grep -q 'VoiceServer.test.py replay --offline ||' deploy/.autodeploy.sh \
    || echo "$(date -Is) deploy-server.sh no longer has the replay line, so this deploy isn't using --offline"
  if sh deploy/.autodeploy.sh; then
    installed=1
    echo "$WANT" > "$STATE"
    echo "$WANT" > "$ISTATE"
    echo "$(date -Is) deployed $WANT"
    ( python3 server/__tests__/VoiceServer.test.py replay > "$HOME/routine-logs/voice-replay.log" 2>&1 \
        && echo "$(date -Is) judged replay passed for ${WANT%% *}" \
        || echo "$(date -Is) judged replay FAILED for ${WANT%% *}: see ~/routine-logs/voice-replay.log" ) >> "$LOG" 2>&1 &
  else
    # Not retried until main moves again (or --force), so a broken commit isn't redeployed every run.
    installed=
    echo "$WANT" > "$STATE"
    echo "$(date -Is) deploy FAILED for $WANT; the running server is whatever the failed step left"
    WHY="deploy FAILED for $WANT"
  fi
  rm -f deploy/.autodeploy.sh
else
  installed=1      # the running server already is this release's server/
  echo "$WANT" > "$STATE"
  echo "$WANT" > "$ISTATE"
  echo "$(date -Is) deployed $WANT (the server's code didn't move, so the server wasn't touched)"
fi
# The car gateway (car/) runs from ~/sunday-car as sunday-car.service: deploy/deploy-car.sh copies
# each changed file to the same path there and restarts the service when its code did. A hand edit
# there is already kept above as drift.
if [ -f deploy/deploy-car.sh ]; then
  sh deploy/deploy-car.sh && echo "$WANT" > "$HOME/voice-assistant/data/car-deployed.sha" || WHY="${WHY:-deploy-car.sh failed for $WANT}"
fi
# This script, the work pickup, the device check, the speech audit and the design upkeep run from copies in ~/bin. Each
# new copy is moved in, so the running copy of this script finishes on the old file.
# They call the server's code by path, so they are only moved in when this release's server/ was
# installed. A deploy that failed left the old server/ running, and copying this release's jobs over
# it points them at files that aren't there. On a failed deploy the jobs stay on the last release that was installed,
# and the next deploy that goes through brings them and server/ forward together.
if [ -n "$installed" ]; then
  for f in voice-autodeploy.sh work-pickup.py sunday-device-check.py speech-audit-run.sh design-upkeep-run.sh; do
    [ -f "ops/$f" ] && [ -f "$HOME/bin/$f" ] || continue
    cmp -s "ops/$f" "$HOME/bin/$f" && continue
    case $f in *.sh) bash -n "ops/$f" 2>/dev/null || { echo "$(date -Is) ops/$f does not parse; ~/bin keeps the old copy"
      WHY="${WHY:-ops/$f does not parse, so ~/bin kept the old copy}"; continue; } ;; esac
    cp -p "ops/$f" "$HOME/bin/$f.new" && chmod +x "$HOME/bin/$f.new" && mv "$HOME/bin/$f.new" "$HOME/bin/$f" \
      && echo "$(date -Is) updated ~/bin/$f" || { echo "$(date -Is) update of ~/bin/$f failed"; WHY="${WHY:-update of ~/bin/$f failed}"; }
  done
else
  echo "$(date -Is) the ~/bin jobs stay on the last installed release, since this deploy installed no server/"
fi
status
