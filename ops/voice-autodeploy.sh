#!/bin/sh
# Runs every minute from cron and deploys whatever part of main moved. --force deploys even
# when main hasn't moved.
set -u
SRC=$HOME/voice-src
STATE=$HOME/voice-assistant/data/autodeploy.sha
# Compare against ISTATE, not STATE: STATE is written even after a failed deploy (so a broken
# commit isn't retried every minute) and would make the next release skip the server.
ISTATE=$HOME/voice-assistant/data/server-installed.sha
LOG=$HOME/routine-logs/voice-autodeploy.log
# cron pipes this job's output, so routine-run.py can't read it there: status() copies this run's
# lines (from MARK on) into the latest log, the other place routine-run.py looks.
LATEST=$HOME/routine-logs/voice-autodeploy-latest.log
mkdir -p "$HOME/routine-logs"
# Cron's own lock does not cover a run by hand (--force), and two runs would clear each other's marks.
exec 8>"$HOME/routine-logs/voice-autodeploy-run.lock"
flock -n 8 || { echo "another autodeploy run is going, so this one did nothing" >&2; exit 75; }
MARK=0      # the redirect, not wc, is what complains on a machine whose log is not there yet
[ -f "$LOG" ] && MARK=$(wc -c < "$LOG" | tr -d " ")
[ -n "$MARK" ] || MARK=0
exec >>"$LOG" 2>&1
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
# A failed step prints "ROUTINE-STATUS: attention <why>", a clean run "ROUTINE-STATUS: ok <what>".
# The iPhone install runs in the background, so its failure stays in IOS_FAIL until one succeeds.
IOS_FAIL=$HOME/routine-logs/ios-install.failed
# An install that can't reach the phone (Mac mini off, phone locked or off the network) is a wait:
# it raises nothing and is retried less often, since each retry is a full Xcode build on the Mac.
IOS_WAIT=$HOME/routine-logs/ios-install.waiting
IOS_WAIT_GRACE=1440   # minutes away or locked before it is raised: a whole day, since an evening away
                      # and a night locked run past eight hours, and only a day with no unlocked try is odd
IOS_WAIT_RETRY=10     # minutes between tries while waiting
# Any other install failure (build, signing, a refused install) has so far cleared itself on a
# retry, so it is held unconfirmed in IOS_UNSURE, retried every minute, and raised only after:
IOS_UNSURE=$HOME/routine-logs/ios-install.unconfirmed
IOS_FAIL_GRACE=30     # minutes failing together, well past every self-clearing failure seen
# A failed attempt's output, kept where the next attempt can't overwrite it; the raise names it.
IOS_KEEP=$HOME/routine-logs/ios-install-failed.log
# The judged replay runs in the background after a deploy and is rerun while REPLAY_FAIL stands,
# so a judge that flipped a case clears itself while a real fault keeps the ticket open.
REPLAY_FAIL=$HOME/routine-logs/voice-replay.failed
# The judge flips a borderline case about one run in fifteen, so a first failure is held here and
# raises nothing; a second, independent failure raises it, about ten minutes behind the deploy.
REPLAY_UNSURE=$HOME/routine-logs/voice-replay.unconfirmed
REPLAY_WAIT_SURE=60     # minutes before a confirmed failure is replayed again, in case the judge settles
REPLAY_WAIT_UNSURE=5    # minutes before an unconfirmed one is replayed to confirm it
# One replay at a time: both of them write voice-replay.log, so two at once would interleave.
REPLAY_LOCK=$HOME/routine-logs/voice-replay.lock
# Folders of hand edits a deploy saved as diffs before overwriting them; every run raises the list
# until it is emptied, so a fix made on the Pi is never undone unseen.
DRIFT_UNREAD=$HOME/routine-logs/voice-drift.unread
# The Mac's live push runs from MAC_LIVE_DIR, a copy no session edits; `MacLive.py install` points
# the LaunchAgent there. The Mac mini gets the same copy and no LaunchAgent: calendar and mail are
# read there. A Mac that answers but refuses keeps its reason in MAC_LIVE_FAIL.
MAC_LIVE_STATE=$HOME/voice-assistant/data/mac-live-installed.sha
MAC_LIVE_FAIL=$HOME/routine-logs/mac-live-install.failed
MAC_LIVE_TRIED=$HOME/routine-logs/mac-live-install.tried
MAC_LIVE_RETRY=10     # minutes between tries; a Mac that doesn't answer is asleep, a wait
MAC_LIVE_DIR=.sunday/live
MAC_LIVE_PATHS="clients/MacLive.py clients/mac popup/services/presences/MacPresenceService.py"
# A deploy whose gate gave the slot up because the host was too busy for its checks (exit 75) is a
# release not yet tried: it is held here, retried every run, and raised only if the host never
# quietens, since a busy minute is a wait and a wait raises nothing.
BUSY_SINCE=$HOME/routine-logs/voice-deploy.busy
BUSY_GRACE=60         # minutes with no quiet enough minute to deploy in before it is raised
WHY=
DID="main has not moved, so nothing was deployed"
status() {
  [ -z "$WHY" ] && [ -s "$IOS_FAIL" ] && WHY=$(cat "$IOS_FAIL")
  [ -z "$WHY" ] && [ -s "$MAC_LIVE_FAIL" ] && WHY=$(cat "$MAC_LIVE_FAIL")
  [ -z "$WHY" ] && [ -s "$REPLAY_FAIL" ] && [ ! -e "$REPLAY_UNSURE" ] && WHY=$(cat "$REPLAY_FAIL")
  [ -z "$WHY" ] && [ -s "$DRIFT_UNREAD" ] && WHY="a deploy overwrote hand edits made on the Pi, saved in $(tr '\n' ' ' < "$DRIFT_UNREAD")\
but read by nobody yet: land each one that is a fix on main or drop it, then empty $DRIFT_UNREAD"
  if [ -n "$WHY" ]; then
    echo "ROUTINE-STATUS: attention $WHY"
  else
    # Said on every clean run: routine-run.py closes a ticket only on a run it reads as ok, and
    # routine-watchdog.py counts a quiet run as one that could close nothing.
    echo "ROUTINE-STATUS: ok $DID"
  fi
  tail -c "+$((MARK + 1))" "$LOG" > "$LATEST.new" 2>/dev/null \
    && mv "$LATEST.new" "$LATEST" || rm -f "$LATEST.new"
  return 0      # the last line of the script is a bare `status`, so its code is the run's code
}
# The voice server can't run crontab itself (its service allows no setgid helper), so its
# Routines list reads this copy, refreshed every run.
crontab -l > "$HOME/voice-assistant/data/crontab.tmp" 2>/dev/null \
  && mv "$HOME/voice-assistant/data/crontab.tmp" "$HOME/voice-assistant/data/crontab.txt"
# sunday-device-check.py fetches this checkout every three minutes, and two fetches at once make
# git refuse the ref update ("cannot lock ref"), so both fetchers wait on this one lock.
FETCH_LOCK=$HOME/routine-logs/sunday-src-fetch.lock
# GitHub is the only step here that needs the public internet, and a name that fails to resolve
# for one minute is a blip, not a fault: this runs again in a minute and the next fetch gets it.
# So the first failures are held here and raise nothing, the fetch is retried every run, and it is
# raised only once it has failed for FETCH_GRACE minutes together - ten straight failed fetches,
# well past any blip, and short enough that a network that is really gone is still reported while
# a release sits undeployed.
FETCH_SINCE=$HOME/routine-logs/voice-fetch.failing
FETCH_GRACE=10
if flock -w 150 "$FETCH_LOCK" git -C "$SRC/Sunday" fetch -q origin main; then
  rm -f "$FETCH_SINCE"
else
  SINCE=$(cat "$FETCH_SINCE" 2>/dev/null)
  case $SINCE in ""|*[!0-9]*) SINCE=$(date +%s) ;; esac
  echo "$SINCE" > "$FETCH_SINCE"
  WAITED=$(( ( $(date +%s) - SINCE ) / 60 ))
  echo "$(date -Is) fetch of Sunday failed, failing $WAITED min; tried again next run"
  DID="waiting to reach GitHub to see whether main has moved, $WAITED min so far"
  if [ "$WAITED" -ge "$FETCH_GRACE" ]; then
    WHY="the autodeploy has not been able to reach GitHub for $WAITED minutes, so anything landed on main is not deployed"
    status; exit 1
  fi
  status; exit 0
fi
WANT=$(git -C "$SRC/Sunday" rev-parse origin/main)
# The iPhone install runs in the background under its own lock and is retried until it succeeds:
# every run while the phone is there to install on, every IOS_WAIT_RETRY minutes while it is not.
IOS_STATE=$HOME/voice-assistant/data/ios-installed.sha
IOS_HAD=$(cat "$IOS_STATE" 2>/dev/null)
IOS_NEW=$WANT
IOS_DUE=1
[ -s "$IOS_WAIT" ] && [ -z "$(find "$IOS_WAIT" -mmin "+$IOS_WAIT_RETRY" 2>/dev/null)" ] && IOS_DUE=
if [ "$IOS_HAD" != "$IOS_NEW" ] && { [ -z "$IOS_HAD" ] || ! git -C "$SRC/Sunday" cat-file -e "$IOS_HAD" 2>/dev/null \
     || ! git -C "$SRC/Sunday" diff --quiet "$IOS_HAD" "$IOS_NEW" -- clients/ios popup/components/drawings/ReactorParts.js; }; then
  # The gate is here and not in the condition above: a wait that is not due yet is still an
  # install owed, and must not fall through to the branch that marks the app current.
  [ -n "$IOS_DUE" ] && ( flock -n 9 || exit 0
    git -C "$SRC/Sunday" show "$IOS_NEW:clients/ios/scripts/mac-install-main.sh" > "$HOME/routine-logs/ios-install.sh"
    [ -s "$HOME/routine-logs/ios-install.sh" ] || { echo "$(date -Is) iPhone app: no mac-install-main.sh at $IOS_NEW"
      echo "iPhone app not installed: main has no mac-install-main.sh" > "$IOS_FAIL"; exit 0; }
    ios_try() {
      ssh -o ConnectTimeout=15 -o BatchMode=yes "$1" 'zsh -s' < "$HOME/routine-logs/ios-install.sh" > "$2" 2>&1
    }
    IOS_OUT=$HOME/routine-logs/ios-install.log
    ios_try trenton-mini "$IOS_OUT"
    IOS_RC=$?
    # The always-on Mac mini installs it. One that finds no phone passes it to the MacBook, whose
    # answer counts only when it found the phone.
    if [ "$IOS_RC" = 255 ] || { [ "$IOS_RC" != 0 ] && grep -q '^no iPhone found$' "$IOS_OUT"; }; then
      ios_try trenton-mac "$IOS_OUT.macbook"
      IOS_RC2=$?
      if [ "$IOS_RC2" != 255 ] && ! grep -q '^no iPhone found$' "$IOS_OUT.macbook"; then
        IOS_RC=$IOS_RC2
        cp -f "$IOS_OUT.macbook" "$IOS_OUT"
      fi
      rm -f "$IOS_OUT.macbook"
    fi
    if [ "$IOS_RC" = 0 ]; then
      echo "$IOS_NEW" > "$IOS_STATE"
      rm -f "$IOS_FAIL" "$IOS_WAIT" "$IOS_UNSURE"
      echo "$(date -Is) iPhone app: main $(echo "$IOS_NEW" | cut -c1-7) installed on his phone"
    else
      # ssh answers 255 when it cannot reach the Mac mini at all; the phone's own two excuses are
      # in the install's output. Those three are waits.
      if [ "$IOS_RC" = 255 ]; then WAIT_WHY="the Mac mini did not answer"
      elif grep -q 'kAMDMobileImageMounterDeviceLocked\|The device is locked' "$HOME/routine-logs/ios-install.log"; then
        WAIT_WHY="his phone was locked"
      elif grep -q '^no iPhone found$' "$HOME/routine-logs/ios-install.log"; then
        WAIT_WHY="his phone was not on the network"
      else WAIT_WHY=
      fi
      if [ -n "$WAIT_WHY" ]; then
        SINCE=$(cut -d" " -f1 "$IOS_WAIT" 2>/dev/null)
        case $SINCE in ""|*[!0-9]*) SINCE=$(date +%s) ;; esac
        echo "$SINCE $WAIT_WHY" > "$IOS_WAIT"
        rm -f "$IOS_UNSURE"      # the phone named its own excuse, so this is a wait and not a fault
        WAITED=$(( ( $(date +%s) - SINCE ) / 60 ))
        echo "$(date -Is) iPhone app: $WAIT_WHY, so main $(echo "$IOS_NEW" | cut -c1-7) is not on it yet; waiting $WAITED min, trying again in $IOS_WAIT_RETRY"
        if [ "$WAITED" -ge "$IOS_WAIT_GRACE" ]; then
          echo "the iPhone app has been waiting $WAITED minutes to go on his phone: $WAIT_WHY on every try (see ~/routine-logs/ios-install.log)" > "$IOS_FAIL"
        else
          rm -f "$IOS_FAIL"      # a raise already standing is a wait now, and a wait raises nothing
        fi
      else
        rm -f "$IOS_WAIT"
        cp -f "$HOME/routine-logs/ios-install.log" "$IOS_KEEP"
        SINCE=$(cat "$IOS_UNSURE" 2>/dev/null)
        case $SINCE in ""|*[!0-9]*) SINCE=$(date +%s) ;; esac
        echo "$SINCE" > "$IOS_UNSURE"
        FAILING=$(( ( $(date +%s) - SINCE ) / 60 ))
        if [ "$FAILING" -ge "$IOS_FAIL_GRACE" ]; then
          echo "$(date -Is) iPhone app: not installed, and every try has failed for $FAILING min (see ~/routine-logs/ios-install-failed.log); tried again next run"
          echo "the iPhone app has failed to install on every try for $FAILING minutes (see ~/routine-logs/ios-install-failed.log)" > "$IOS_FAIL"
        else
          rm -f "$IOS_FAIL"      # one failure is unconfirmed, and an unconfirmed one raises nothing
          echo "$(date -Is) iPhone app: not installed yet (see ~/routine-logs/ios-install-failed.log); failing $FAILING min, held unconfirmed, tried again next run"
        fi
      fi
    fi ) 9>"$HOME/routine-logs/ios-install.lock" >> "$LOG" 2>&1 &
elif [ "$IOS_HAD" != "$IOS_NEW" ]; then
  echo "$IOS_NEW" > "$IOS_STATE"      # main moved without touching the app: it's still current
  rm -f "$IOS_FAIL" "$IOS_WAIT" "$IOS_UNSURE"
fi
# The Mac's live push: copied to the Mac when this release moved its code, or when no copy is
# recorded yet, which is how the first run moves the LaunchAgent off the Mac's checkout. MAC_LIVE_TRIED
# names the paths too, so a release tried without all of them is tried again at once.
MAC_LIVE_FILES=$(git -C "$SRC/Sunday" ls-tree -r --name-only "$WANT" -- $MAC_LIVE_PATHS)
MAC_LIVE_HAD=$(cat "$MAC_LIVE_STATE" 2>/dev/null)
if [ "$MAC_LIVE_HAD" != "$WANT" ]; then
  if [ -n "$MAC_LIVE_HAD" ] && git -C "$SRC/Sunday" cat-file -e "$MAC_LIVE_HAD" 2>/dev/null \
     && git -C "$SRC/Sunday" diff --quiet "$MAC_LIVE_HAD" "$WANT" -- $MAC_LIVE_PATHS; then
    echo "$WANT" > "$MAC_LIVE_STATE"      # main moved without touching the push: the Mac's copy is still main's
    rm -f "$MAC_LIVE_FAIL"
  elif [ "$(cat "$MAC_LIVE_TRIED" 2>/dev/null)" != "$WANT $MAC_LIVE_PATHS" ] \
       || [ -n "$(find "$MAC_LIVE_TRIED" -mmin "+$MAC_LIVE_RETRY" 2>/dev/null)" ]; then
    echo "$WANT $MAC_LIVE_PATHS" > "$MAC_LIVE_TRIED"
    MAC_LIVE_TAR=$HOME/routine-logs/mac-live.tar
    MAC_LIVE_LOG=$HOME/routine-logs/mac-live-install.log
    MAC_LIVE_TMP=$(mktemp -d)
    MAC_LIVE_SWAP="rm -rf $MAC_LIVE_DIR.new && mkdir -p $MAC_LIVE_DIR.new \
      && tar -x -f - -C $MAC_LIVE_DIR.new && rm -rf $MAC_LIVE_DIR.old \
      && { [ ! -d $MAC_LIVE_DIR ] || mv $MAC_LIVE_DIR $MAC_LIVE_DIR.old; } && mv $MAC_LIVE_DIR.new $MAC_LIVE_DIR"
    # Parsed here first, so a release whose push code does not compile never replaces a working copy.
    if ! { git -C "$SRC/Sunday" archive -o "$MAC_LIVE_TAR" "$WANT" -- $MAC_LIVE_FILES \
           && tar -x -C "$MAC_LIVE_TMP" -f "$MAC_LIVE_TAR" \
           && (cd "$MAC_LIVE_TMP" && python3 -m py_compile $MAC_LIVE_FILES); } > "$MAC_LIVE_LOG" 2>&1; then
      echo "$(date -Is) Mac live push: main $(echo "$WANT" | cut -c1-7) does not compile, so the Mac keeps its copy (see $MAC_LIVE_LOG)"
      echo "the Mac's live push was not updated: main $(echo "$WANT" | cut -c1-7)'s push code does not compile (see $MAC_LIVE_LOG)" > "$MAC_LIVE_FAIL"
    elif ssh -o ConnectTimeout=15 -o BatchMode=yes trenton-mini "$MAC_LIVE_SWAP" < "$MAC_LIVE_TAR" > "$MAC_LIVE_LOG" 2>&1 \
         && ssh -o ConnectTimeout=15 -o BatchMode=yes trenton-mac "$MAC_LIVE_SWAP \
              && /usr/bin/python3 $MAC_LIVE_DIR/clients/MacLive.py install" < "$MAC_LIVE_TAR" > "$MAC_LIVE_LOG" 2>&1; then
      echo "$WANT" > "$MAC_LIVE_STATE"
      rm -f "$MAC_LIVE_FAIL"
      echo "$(date -Is) Mac live push: main $(echo "$WANT" | cut -c1-7) copied to ~/$MAC_LIVE_DIR on the Mac mini and the Mac, and the LaunchAgent pointed at it: $(tail -1 "$MAC_LIVE_LOG")"
    elif [ $? = 255 ]; then
      echo "$(date -Is) Mac live push: a Mac did not answer, so main $(echo "$WANT" | cut -c1-7) is not on it yet; trying again in $MAC_LIVE_RETRY min"
    else
      echo "$(date -Is) Mac live push: a Mac answered but the copy or the install failed (see $MAC_LIVE_LOG); trying again in $MAC_LIVE_RETRY min"
      echo "the Mac's live push is not on main $(echo "$WANT" | cut -c1-7): a Mac answered but the copy or the install failed: $(tail -1 "$MAC_LIVE_LOG" | cut -c1-200)" > "$MAC_LIVE_FAIL"
    fi
    rm -rf "$MAC_LIVE_TMP" "$MAC_LIVE_TAR"
  fi
fi
# The checkout is already at $WANT but the phone gateway isn't: deploy it now, since the release
# check below would skip it.
PHONE_STATE=$HOME/voice-assistant/data/phone-deployed.sha
if [ "$(cat "$PHONE_STATE" 2>/dev/null)" != "$WANT" ] && [ "$(git -C "$SRC/Sunday" rev-parse HEAD 2>/dev/null)" = "$WANT" ] \
   && [ -f "$SRC/Sunday/deploy/deploy-phone.sh" ]; then
  (cd "$SRC/Sunday" && sh deploy/deploy-phone.sh) && echo "$WANT" > "$PHONE_STATE" || WHY="deploy-phone.sh failed for $WANT"
fi
DEVICES_STATE=$HOME/voice-assistant/data/devices-deployed.sha
if [ "$(cat "$DEVICES_STATE" 2>/dev/null)" != "$WANT" ] && [ "$(git -C "$SRC/Sunday" rev-parse HEAD 2>/dev/null)" = "$WANT" ] \
   && [ -f "$SRC/Sunday/deploy/deploy-devices.sh" ]; then
  (cd "$SRC/Sunday" && sh deploy/deploy-devices.sh) && echo "$WANT" > "$DEVICES_STATE" || WHY="${WHY:-deploy-devices.sh failed for $WANT}"
fi
SITE_STATE=$HOME/voice-assistant/data/site-deployed.sha
if [ "$(cat "$SITE_STATE" 2>/dev/null)" != "$WANT" ] && [ "$(git -C "$SRC/Sunday" rev-parse HEAD 2>/dev/null)" = "$WANT" ] \
   && [ -f "$SRC/Sunday/deploy/deploy-site.sh" ]; then
  (cd "$SRC/Sunday" && sh deploy/deploy-site.sh) && echo "$WANT" > "$SITE_STATE" || WHY="${WHY:-deploy-site.sh failed for $WANT}"
fi
if [ "$WANT" = "$(cat "$STATE" 2>/dev/null)" ] && [ "${1:-}" != "--force" ]; then
  # STATE moves on even after a failed deploy, so only ISTATE says whether the running server is
  # main's; until it is, every run repeats the failed run's words.
  [ "$(cut -d" " -f1 "$ISTATE" 2>/dev/null)" = "$WANT" ] || WHY="${WHY:-deploy FAILED for $WANT}"
  # The judged replay of a failed check is run again from the installed checkout: within minutes
  # while the failure is unconfirmed, then hourly once a second replay has confirmed it.
  REPLAY_WAIT=$REPLAY_WAIT_SURE
  [ -e "$REPLAY_UNSURE" ] && REPLAY_WAIT=$REPLAY_WAIT_UNSURE
  if [ -s "$REPLAY_FAIL" ] && [ -n "$(find "$REPLAY_FAIL" -mmin "+$REPLAY_WAIT" 2>/dev/null)" ] \
     && [ "$(cut -d" " -f1 "$ISTATE" 2>/dev/null)" = "$WANT" ]; then
    touch "$REPLAY_FAIL"      # the clock restarts at the launch, so the next minute doesn't start a second one
    ( flock -n 9 || exit 0
      cd "$SRC/Sunday" && python3 server/__tests__/VoiceServer.test.py replay > "$HOME/routine-logs/voice-replay.log" 2>&1 \
        && { rm -f "$REPLAY_FAIL" "$REPLAY_UNSURE"; echo "$(date -Is) judged replay passed on its retry for $WANT"; } \
        || { rm -f "$REPLAY_UNSURE"      # it failed twice over, so from here it is the run's status
             echo "$(date -Is) judged replay FAILED again for $WANT: see ~/routine-logs/voice-replay.log"; } ) 9>"$REPLAY_LOCK" >> "$LOG" 2>&1 &
  fi
  status; exit 0
fi
echo "$(date -Is) deploying $WANT"
git -C "$SRC/Sunday" checkout -q -B main origin/main && git -C "$SRC/Sunday" reset -q --hard origin/main \
  || { echo "$(date -Is) checkout of $WANT failed; tried again next run"; WHY="checkout of $WANT failed"; status; exit 1; }
cd "$SRC/Sunday" || { echo "$(date -Is) no checkout at $SRC/Sunday; tried again next run"; WHY="no checkout at $SRC/Sunday"; status; exit 1; }
# A hand edit to a live file is first saved as a diff in ~/voice-assistant/data/drift/<time>/.
# A file matching the release tried last (STATE) or the car's last deploy is not a hand edit.
keep_drift() {   # path in the repo, the live file, its name in the log, the diff's name
  git show "$PREV:$1" | cmp -s - "$2" && return
  for c in $TRIED $CAR_HAD; do
    git show "$c:$1" 2>/dev/null | cmp -s - "$2" && return
  done
  mkdir -p "$DRIFT"
  git show "$PREV:$1" | diff -u - "$2" > "$DRIFT/$4"
  echo "$(date -Is) drift: $3 was changed on the Pi outside a release; kept in $DRIFT/$4"
}
PREV=$(cut -d" " -f1 "$ISTATE" 2>/dev/null)
TRIED=$(cut -d" " -f1 "$STATE" 2>/dev/null)
git cat-file -e "$TRIED" 2>/dev/null || TRIED=
CAR_HAD=$(cut -d" " -f1 "$PHONE_STATE" 2>/dev/null)
git cat-file -e "$CAR_HAD" 2>/dev/null || CAR_HAD=
if [ -n "$PREV" ] && git cat-file -e "$PREV" 2>/dev/null; then
  DRIFT=$HOME/voice-assistant/data/drift/$(date +%Y%m%d-%H%M%S)
  for f in $(cat "$HOME/voice-assistant/data/deployed.txt" 2>/dev/null) ; do
    case $f in *.py|*.md|*.sh|*.txt) ;; *) continue ;; esac
    src=server/$f
    git cat-file -e "$PREV:$src" 2>/dev/null || continue
    [ -f "$HOME/voice-assistant/$f" ] || continue
    keep_drift "$src" "$HOME/voice-assistant/$f" "$f" "$(echo "$f" | tr / -).diff"
  done
  for f in $(git ls-tree -r --name-only "$PREV" phone/ | sed 's|^phone/||'); do
    [ -f "$HOME/sunday-phone/$f" ] || continue
    keep_drift "phone/$f" "$HOME/sunday-phone/$f" "phone/$f" "car-$(echo "$f" | tr / -).diff"
  done
  [ -d "$DRIFT" ] && echo "$DRIFT" >> "$DRIFT_UNREAD"
fi
# A deploy that fails after deploy-server.sh began copying (it makes COPIED) may leave a broken
# server; rollback() redeploys ISTATE's commit from its own worktree through the same checks.
COPIED=$HOME/routine-logs/voice-deploy.copied
# deploy-server.sh restarts the server and then runs its end-to-end checks (the health wait, the
# phone endpoint, the live replay), so a failure in those is a failure after the restart and the
# server IS running what that run copied. RESTARTED says which side of the restart it got to.
RESTARTED=$HOME/routine-logs/voice-deploy.restarted
# The same two markers for the rollback's own run: its checks come after its copy and its restart,
# so these say whether the host's files are the last installed release's or still the failed
# deploy's, and whether the rollback got far enough to put its files into the running server.
RB_COPIED=$HOME/routine-logs/voice-rollback.copied
RB_RESTARTED=$HOME/routine-logs/voice-rollback.restarted
# A rollback runs the deploy script of the release it is putting back, and a release from before
# the restart mark existed makes none: this says so, rather than letting a missing mark read as a
# restart that did not happen.
RB_UNMARKED=$HOME/routine-logs/voice-rollback.unmarked
# The two halves of a failed deploy's status line, worded from those marks alone. Each is read
# after rollback() returned non-zero, and each says what the host's files are and what the server
# is running - never that a run did not restart when its mark says it did.
after_rollback_copy() {
  if [ -e "$RB_RESTARTED" ]; then
    echo "and the rollback restarted the server on them, so Sunday is running that release again, on checks that did not pass"
  elif [ -e "$RB_UNMARKED" ]; then
    echo "and that release predates the restart mark, so its own deploy script left none and whether the rollback restarted the server is not recorded"
  elif [ -e "$RESTARTED" ]; then
    echo "and the rollback stopped before its own restart, while the failed deploy had already restarted the server, so Sunday is running the failed release's code"
  else
    echo "and neither run restarted the server, so Sunday is still running the release it was"
  fi
}
no_rollback_copy() {
  if [ -e "$RESTARTED" ]; then
    echo "and the failed deploy had already restarted the server on its own files, so Sunday is running the broken release"
  else
    echo "and no run restarted the server, so Sunday is still running the release it was, though the broken files are on the host and the next restart would bring them up"
  fi
}
ROLLBACK_TREE=$HOME/routine-logs/voice-rollback-tree
rollback() {
  GOOD=$(cut -d" " -f1 "$ISTATE" 2>/dev/null)
  [ -n "$GOOD" ] && [ "$GOOD" != "$WANT" ] && git cat-file -e "$GOOD" 2>/dev/null \
    || { echo "$(date -Is) rollback: no last installed release to put back"; return 1; }
  echo "$(date -Is) rollback: putting back the last installed release $GOOD"
  git worktree remove --force "$ROLLBACK_TREE" 2>/dev/null; rm -rf "$ROLLBACK_TREE"; git worktree prune
  git worktree add -q --detach "$ROLLBACK_TREE" "$GOOD" || { echo "$(date -Is) rollback: no worktree at $GOOD"; return 1; }
  sed 's/VoiceServer.test.py replay ||/VoiceServer.test.py replay --offline ||/' "$ROLLBACK_TREE/deploy/deploy-server.sh" \
    > "$ROLLBACK_TREE/deploy/.autodeploy.sh"
  rm -f "$RB_COPIED" "$RB_RESTARTED" "$RB_UNMARKED"
  grep -q 'DEPLOY_RESTARTED' "$ROLLBACK_TREE/deploy/.autodeploy.sh" \
    || { : > "$RB_UNMARKED"; echo "$(date -Is) rollback: $GOOD predates the restart mark, so this rollback cannot say whether it restarted the server"; }
  if DEPLOY_COPIED=$RB_COPIED DEPLOY_RESTARTED=$RB_RESTARTED sh "$ROLLBACK_TREE/deploy/.autodeploy.sh"; then rolled=0; else rolled=1; fi
  git worktree remove --force "$ROLLBACK_TREE" 2>/dev/null; rm -rf "$ROLLBACK_TREE"; git worktree prune
  if [ "$rolled" = 0 ]; then
    echo "$(date -Is) rollback: $GOOD is installed again and passed the checks"
  else
    echo "$(date -Is) rollback FAILED: $GOOD did not pass the checks when put back"
  fi
  return "$rolled"
}
# The server is deployed when its code moved (server/ or deploy/), or on --force.
server=1
if [ -n "$PREV" ] && [ "${1:-}" != "--force" ] \
   && git cat-file -e "$PREV" 2>/dev/null && git diff --quiet "$PREV" HEAD -- server deploy; then
  server=
fi
if [ -n "$server" ]; then
  # The deploy gates on the conversation replay's code checks; the model-judged replay runs after
  # it and only reports, since its judge flips a case now and then.
  sed 's/VoiceServer.test.py replay ||/VoiceServer.test.py replay --offline ||/' deploy/deploy-server.sh > deploy/.autodeploy.sh
  grep -q 'VoiceServer.test.py replay --offline ||' deploy/.autodeploy.sh \
    || echo "$(date -Is) deploy-server.sh no longer has the replay line, so this deploy isn't using --offline"
  rm -f "$COPIED" "$RB_COPIED" "$RESTARTED" "$RB_RESTARTED" "$RB_UNMARKED"
  DEPLOY_COPIED=$COPIED DEPLOY_RESTARTED=$RESTARTED sh deploy/.autodeploy.sh && drc=0 || drc=$?
  if [ "$drc" = 0 ]; then
    installed=1
    rm -f "$BUSY_SINCE"
    echo "$WANT" > "$STATE"
    echo "$WANT" > "$ISTATE"
    echo "$(date -Is) deployed $WANT"
    DID="deployed $(echo "$WANT" | cut -c1-7)"
    ( flock -w 600 9 || exit 0
      python3 server/__tests__/VoiceServer.test.py replay > "$HOME/routine-logs/voice-replay.log" 2>&1 \
        && { rm -f "$REPLAY_FAIL" "$REPLAY_UNSURE"; echo "$(date -Is) judged replay passed for ${WANT%% *}"; } \
        || { echo "the judged replay failed on the installed server (see ~/routine-logs/voice-replay.log)" > "$REPLAY_FAIL"
             : > "$REPLAY_UNSURE"      # one run of a flipping judge raises nothing; the retry above confirms it
             echo "$(date -Is) judged replay FAILED for ${WANT%% *}: see ~/routine-logs/voice-replay.log"; } ) 9>"$REPLAY_LOCK" >> "$LOG" 2>&1 &
  elif [ "$drc" = 75 ]; then
    # The gate gave the slot up before anything was copied, so there is nothing to put back and no
    # release has failed. STATE is left where it is on purpose: the next run deploys this commit.
    installed=
    SINCE=$(cat "$BUSY_SINCE" 2>/dev/null)
    case $SINCE in ""|*[!0-9]*) SINCE=$(date +%s) ;; esac
    echo "$SINCE" > "$BUSY_SINCE"
    WAITED=$(( ( $(date +%s) - SINCE ) / 60 ))
    echo "$(date -Is) deploy of $WANT put off: the host was too busy for the deploy's checks, waiting $WAITED min; tried again next run"
    DID="waiting for a quiet enough host to deploy $(echo "$WANT" | cut -c1-7), $WAITED min so far"
    if [ "$WAITED" -ge "$BUSY_GRACE" ]; then
      WHY="the voice deploy has found no quiet enough minute to run its checks in for $WAITED minutes, so main $(echo "$WANT" | cut -c1-7) is not on the server yet"
    fi
  else
    # Not retried until main moves again (or --force), so a broken commit isn't redeployed every run.
    installed=
    rm -f "$BUSY_SINCE"
    echo "$WANT" > "$STATE"
    if [ -e "$RESTARTED" ]; then
      echo "$(date -Is) deploy FAILED for $WANT after its restart, so the running server is this release's code"
    else
      echo "$(date -Is) deploy FAILED for $WANT before its restart, so the running server was not touched"
    fi
    WHY="deploy FAILED for $WANT"
    if [ -e "$COPIED" ]; then
      if rollback; then
        WHY="$WHY; the last installed release $(echo "$GOOD" | cut -c1-7) was put back and the server restarted on it"
      elif [ -e "$RB_COPIED" ]; then
        # Its checks failed after its copy, so the host holds the last installed release's files;
        # which release is running depends on how far each run got, which the restart marks say.
        WHY="$WHY, and the last installed release $(echo "$GOOD" | cut -c1-7) did not pass the checks when it was put back, though its files are back on the host $(after_rollback_copy)"
      else
        WHY="$WHY, and putting back the last installed release failed before its files were copied, $(no_rollback_copy)"
      fi
    fi
  fi
  rm -f "$COPIED" "$RB_COPIED" "$RESTARTED" "$RB_RESTARTED" "$RB_UNMARKED"
  rm -f deploy/.autodeploy.sh
else
  installed=1      # the running server already is this release's server/
  echo "$WANT" > "$STATE"
  echo "$WANT" > "$ISTATE"
  echo "$(date -Is) deployed $WANT (the server's code didn't move, so the server wasn't touched)"
  DID="deployed $(echo "$WANT" | cut -c1-7); the server's code didn't move, so the server wasn't touched"
fi
if [ -f deploy/deploy-phone.sh ]; then
  sh deploy/deploy-phone.sh && echo "$WANT" > "$HOME/voice-assistant/data/phone-deployed.sha" || WHY="${WHY:-deploy-phone.sh failed for $WANT}"
fi
if [ -f deploy/deploy-devices.sh ]; then
  sh deploy/deploy-devices.sh && echo "$WANT" > "$HOME/voice-assistant/data/devices-deployed.sha" || WHY="${WHY:-deploy-devices.sh failed for $WANT}"
fi
if [ -f deploy/deploy-site.sh ]; then
  sh deploy/deploy-site.sh && echo "$WANT" > "$HOME/voice-assistant/data/site-deployed.sha" || WHY="${WHY:-deploy-site.sh failed for $WANT}"
fi
# The ~/bin jobs call server/ code by path, so update them only when this release's server/ was
# installed. Copies are moved in by rename, so this running script finishes on the old file.
if [ -n "$installed" ]; then
  # The modules sunday-device-check.py imports go in before it, and it waits for a copy that failed.
  CHECKS=services/device_checks
  CHECKS_IN=1
  if [ -d "ops/$CHECKS" ] && ! diff -rq -x __pycache__ "ops/$CHECKS" "$HOME/bin/$CHECKS" >/dev/null 2>&1; then
    rm -rf "$HOME/bin/$CHECKS.new"
    mkdir -p "$HOME/bin/services" && cp -Rp "ops/$CHECKS" "$HOME/bin/$CHECKS.new" && rm -rf "$HOME/bin/$CHECKS" \
      && mv "$HOME/bin/$CHECKS.new" "$HOME/bin/$CHECKS" && echo "$(date -Is) updated ~/bin/$CHECKS" \
      || { CHECKS_IN=; echo "$(date -Is) update of ~/bin/$CHECKS failed"; WHY="${WHY:-update of ~/bin/$CHECKS failed}"; }
  fi
  for f in voice-autodeploy.sh work-pickup.py sunday-device-check.py speech-audit-run.sh design-upkeep-run.sh \
           supabase-mcp-refresh.py; do
    [ -f "ops/$f" ] && [ -f "$HOME/bin/$f" ] || continue
    cmp -s "ops/$f" "$HOME/bin/$f" && continue
    [ "$f" = sunday-device-check.py ] && [ -z "$CHECKS_IN" ] && continue
    case $f in *.sh) bash -n "ops/$f" 2>/dev/null || { echo "$(date -Is) ops/$f does not parse; ~/bin keeps the old copy"
      WHY="${WHY:-ops/$f does not parse, so ~/bin kept the old copy}"; continue; } ;; esac
    cp -p "ops/$f" "$HOME/bin/$f.new" && chmod +x "$HOME/bin/$f.new" && mv "$HOME/bin/$f.new" "$HOME/bin/$f" \
      && echo "$(date -Is) updated ~/bin/$f" || { echo "$(date -Is) update of ~/bin/$f failed"; WHY="${WHY:-update of ~/bin/$f failed}"; }
  done
else
  echo "$(date -Is) the ~/bin jobs stay on the last installed release, since this deploy installed no server/"
fi
status
