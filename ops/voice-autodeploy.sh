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
# routine-run.py reads a run's output from the file cron pointed stdout at, and cron pipes this
# job's output rather than writing it to a file, so everything below the exec is invisible to it:
# a failed run reached its ticket as a bare "exit 1" with no reason in it. Note where this run's
# lines start in the shared log, so status() can leave just those lines in the latest log, which
# is the other place routine-run.py looks.
LATEST=$HOME/routine-logs/voice-autodeploy-latest.log
mkdir -p "$HOME/routine-logs"
MARK=0      # the redirect, not wc, is what complains on a machine whose log is not there yet
[ -f "$LOG" ] && MARK=$(wc -c < "$LOG" | tr -d " ")
[ -n "$MARK" ] || MARK=0
exec >>"$LOG" 2>&1
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
# Any failed step prints "ROUTINE-STATUS: attention <why>"; a clean run prints "ROUTINE-STATUS: ok"
# and what it did. The iPhone
# install runs in the background, so its failure stays in IOS_FAIL until an install succeeds.
IOS_FAIL=$HOME/routine-logs/ios-install.failed
# The phone takes the app only while the Mac is awake and the phone is unlocked and on the
# network, and none of that is this machine's to arrange. At 04:53 on 5 December the build
# succeeded and the install failed on kAMDMobileImageMounterDeviceLocked - the phone was locked
# overnight - which put the run on attention in the same minute, opened a ticket and woke a repair
# turn, when the one thing that would have installed it was the phone being unlocked again. The
# same failure cleared itself on 3 December, twenty minutes and twenty full Xcode builds later. So
# an install that never reached an available phone waits in IOS_WAIT instead: it raises nothing,
# and it is tried again every IOS_WAIT_RETRY minutes rather than every minute, since the retry
# rebuilds the app from scratch on the Mac. It is raised only once the phone has been away or locked for
# IOS_WAIT_GRACE minutes together, which is longer than a night and so is no longer something
# waiting can fix. Every other install failure - the build, the signing, the install itself - is
# still raised in the minute it happens. IOS_WAIT holds the minute the wait began; its mtime is
# the last attempt.
IOS_WAIT=$HOME/routine-logs/ios-install.waiting
IOS_WAIT_GRACE=480
IOS_WAIT_RETRY=10
# Every other install failure - a failed build, a failed signing, an install the phone refused for
# a reason not named above - is retried every minute too, and until now the first one raised the
# status in the minute it happened. All three of them so far cleared themselves on a later try
# with nothing changed: 08:16 on 3 December, five minutes later; 04:53 on 5 December, eleven
# minutes later; 06:10 on 5 December, thirty-three seconds later, and that one still opened a
# ticket and woke a repair turn, which found the app installed and the install log showing a clean
# build. So the first one is held unconfirmed in IOS_UNSURE, the way a judged replay's first
# failure is: it raises nothing, it is still retried every minute, and it is raised only once the
# install has been failing for IOS_FAIL_GRACE minutes together, which is well past every
# self-clearing one seen. IOS_UNSURE holds the minute the failures began.
IOS_UNSURE=$HOME/routine-logs/ios-install.unconfirmed
IOS_FAIL_GRACE=30
# The install writes its output to one file that the next attempt overwrites - the attempt a
# minute later, and the success after it. The ticket for the 06:10 failure on 5 December therefore
# pointed at the log of a clean install. A failed attempt keeps its own output here, where no
# success overwrites it, and the raise names this file instead.
IOS_KEEP=$HOME/routine-logs/ios-install-failed.log
# The model-judged replay also runs in the background, after a deploy; its failure stays in
# REPLAY_FAIL, and the replay is run again while it stays, so a judge that flipped a case
# clears itself while a real fault keeps the ticket open.
REPLAY_FAIL=$HOME/routine-logs/voice-replay.failed
# The judge flips a borderline case about one run in fifteen, and until now a flip put the run on
# attention within the minute: every judged failure from 2 to 4 December opened a ticket and woke
# a repair turn, and every one of them cleared itself on the retry an hour later. So the first
# failure is held as unconfirmed and raises nothing, the retry of an unconfirmed failure comes in
# minutes instead of an hour, and the status is raised only when a second, independent replay
# fails as well. A real fault is still reported, about ten minutes behind the deploy.
REPLAY_UNSURE=$HOME/routine-logs/voice-replay.unconfirmed
REPLAY_WAIT_SURE=60     # minutes before a confirmed failure is replayed again, in case the judge settles
REPLAY_WAIT_UNSURE=5    # minutes before an unconfirmed one is replayed to confirm it
# One replay at a time: both of them write voice-replay.log, so two at once would interleave.
REPLAY_LOCK=$HOME/routine-logs/voice-replay.lock
# A deploy that finds a file on the Pi changed outside a release saves the hand edit as a diff and
# lists its folder here. Every run raises the list until whoever reads it empties it, so a fix made
# on the Pi is never undone by a deploy with nobody told.
DRIFT_UNREAD=$HOME/routine-logs/voice-drift.unread
# The Mac's live push (clients/MacLive.py, which the LaunchAgent com.sunday.live runs every minute)
# ran from the Mac's own Sunday checkout, and nothing moved that checkout to main: on 7 December the
# ship janitor left it behind main because its tree was dirty, so a fix that landed could sit unrun
# on the Mac while the push stayed broken. So every release that moves the push code is copied to
# MAC_LIVE_DIR on the Mac, a folder of its own that no session edits, and MacLive.py install there
# points the LaunchAgent at that copy. A Mac that does not answer is asleep and pushes nothing
# anyway: that is a wait, tried again every MAC_LIVE_RETRY minutes, and raises nothing. A Mac that
# answers and refuses the copy or the install keeps its reason in MAC_LIVE_FAIL, which every run
# raises until a copy goes in. MAC_LIVE_TRIED holds the release last tried; its mtime is the try.
MAC_LIVE_STATE=$HOME/voice-assistant/data/mac-live-installed.sha
MAC_LIVE_FAIL=$HOME/routine-logs/mac-live-install.failed
MAC_LIVE_TRIED=$HOME/routine-logs/mac-live-install.tried
MAC_LIVE_RETRY=10
MAC_LIVE_DIR=.sunday/live
MAC_LIVE_FILES="clients/MacLive.py popup/services/presences/MacPresenceService.py"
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
    # routine-run.py closes a ticket only on a run it can read as ok. This used to say so only
    # while a ticket or a send hold waited, read from this routine's own state files, and stay
    # quiet the rest of the minutes. routine-watchdog.py then counted every quiet run as a run
    # that could close nothing, since from the ledger a run that held its line back and a run
    # with no line to print read the same. Said on every clean run instead, which is what every
    # other routine here does.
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
# sunday-device-check.py fetches this same checkout every three minutes, and two fetches at once
# make git refuse the ref update ("cannot lock ref 'refs/remotes/origin/main'"), which failed this
# run at 20:06 on 2 December and 13:15 on 3 December, both minutes divisible by three. Both
# fetchers wait on one lock instead.
FETCH_LOCK=$HOME/routine-logs/sunday-src-fetch.lock
flock -w 150 "$FETCH_LOCK" git -C "$SRC/Sunday" fetch -q origin main || { echo "$(date -Is) fetch of Sunday failed"; WHY="fetch of Sunday failed"; status; exit 1; }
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
    if ssh -o ConnectTimeout=15 -o BatchMode=yes trenton-mac 'zsh -s' < "$HOME/routine-logs/ios-install.sh" \
         > "$HOME/routine-logs/ios-install.log" 2>&1; then
      echo "$IOS_NEW" > "$IOS_STATE"
      rm -f "$IOS_FAIL" "$IOS_WAIT" "$IOS_UNSURE"
      echo "$(date -Is) iPhone app: main $(echo "$IOS_NEW" | cut -c1-7) installed on his phone"
    else
      # ssh answers 255 when it cannot reach the Mac at all, which is what a sleeping Mac looks
      # like; the phone's own two excuses are in the install's output. Those three are waits.
      IOS_RC=$?
      if [ "$IOS_RC" = 255 ]; then WAIT_WHY="the Mac did not answer"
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
# recorded yet, which is how the first run moves the LaunchAgent off the Mac's checkout.
MAC_LIVE_HAD=$(cat "$MAC_LIVE_STATE" 2>/dev/null)
if [ "$MAC_LIVE_HAD" != "$WANT" ]; then
  if [ -n "$MAC_LIVE_HAD" ] && git -C "$SRC/Sunday" cat-file -e "$MAC_LIVE_HAD" 2>/dev/null \
     && git -C "$SRC/Sunday" diff --quiet "$MAC_LIVE_HAD" "$WANT" -- $MAC_LIVE_FILES; then
    echo "$WANT" > "$MAC_LIVE_STATE"      # main moved without touching the push: the Mac's copy is still main's
    rm -f "$MAC_LIVE_FAIL"
  elif [ "$(cat "$MAC_LIVE_TRIED" 2>/dev/null)" != "$WANT" ] \
       || [ -n "$(find "$MAC_LIVE_TRIED" -mmin "+$MAC_LIVE_RETRY" 2>/dev/null)" ]; then
    echo "$WANT" > "$MAC_LIVE_TRIED"
    MAC_LIVE_TAR=$HOME/routine-logs/mac-live.tar
    MAC_LIVE_LOG=$HOME/routine-logs/mac-live-install.log
    MAC_LIVE_TMP=$(mktemp -d)
    # Parsed here first, so a release whose push code does not compile never replaces a working copy.
    if ! { git -C "$SRC/Sunday" archive -o "$MAC_LIVE_TAR" "$WANT" -- $MAC_LIVE_FILES \
           && tar -x -C "$MAC_LIVE_TMP" -f "$MAC_LIVE_TAR" \
           && (cd "$MAC_LIVE_TMP" && python3 -m py_compile $MAC_LIVE_FILES); } > "$MAC_LIVE_LOG" 2>&1; then
      echo "$(date -Is) Mac live push: main $(echo "$WANT" | cut -c1-7) does not compile, so the Mac keeps its copy (see $MAC_LIVE_LOG)"
      echo "the Mac's live push was not updated: main $(echo "$WANT" | cut -c1-7)'s push code does not compile (see $MAC_LIVE_LOG)" > "$MAC_LIVE_FAIL"
    elif ssh -o ConnectTimeout=15 -o BatchMode=yes trenton-mac "rm -rf $MAC_LIVE_DIR.new && mkdir -p $MAC_LIVE_DIR.new \
           && tar -x -f - -C $MAC_LIVE_DIR.new && rm -rf $MAC_LIVE_DIR.old \
           && { [ ! -d $MAC_LIVE_DIR ] || mv $MAC_LIVE_DIR $MAC_LIVE_DIR.old; } && mv $MAC_LIVE_DIR.new $MAC_LIVE_DIR \
           && /usr/bin/python3 $MAC_LIVE_DIR/clients/MacLive.py install" < "$MAC_LIVE_TAR" > "$MAC_LIVE_LOG" 2>&1; then
      echo "$WANT" > "$MAC_LIVE_STATE"
      rm -f "$MAC_LIVE_FAIL"
      echo "$(date -Is) Mac live push: main $(echo "$WANT" | cut -c1-7) copied to ~/$MAC_LIVE_DIR on the Mac and the LaunchAgent pointed at it: $(tail -1 "$MAC_LIVE_LOG")"
    elif [ $? = 255 ]; then
      echo "$(date -Is) Mac live push: the Mac did not answer, so main $(echo "$WANT" | cut -c1-7) is not on it yet; trying again in $MAC_LIVE_RETRY min"
    else
      echo "$(date -Is) Mac live push: the Mac answered but the copy or the install failed (see $MAC_LIVE_LOG); trying again in $MAC_LIVE_RETRY min"
      echo "the Mac's live push is not on main $(echo "$WANT" | cut -c1-7): the Mac answered but the copy or the install failed: $(tail -1 "$MAC_LIVE_LOG" | cut -c1-200)" > "$MAC_LIVE_FAIL"
    fi
    rm -rf "$MAC_LIVE_TMP" "$MAC_LIVE_TAR"
  fi
fi
# The checkout is already at $WANT but the car isn't: deploy the car now, since the release
# check below would skip it.
CAR_STATE=$HOME/voice-assistant/data/car-deployed.sha
if [ "$(cat "$CAR_STATE" 2>/dev/null)" != "$WANT" ] && [ "$(git -C "$SRC/Sunday" rev-parse HEAD 2>/dev/null)" = "$WANT" ] \
   && [ -f "$SRC/Sunday/deploy/deploy-car.sh" ]; then
  (cd "$SRC/Sunday" && sh deploy/deploy-car.sh) && echo "$WANT" > "$CAR_STATE" || WHY="deploy-car.sh failed for $WANT"
fi
if [ "$WANT" = "$(cat "$STATE" 2>/dev/null)" ] && [ "${1:-}" != "--force" ]; then
  # STATE moves on even after a failed deploy, so only ISTATE says whether the running server is
  # main's. While it is not, every run says so in the same words the failed run used, until main
  # moves and a deploy installs it.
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
# The deploy overwrites live files, so a hand edit is first saved as a diff in
# ~/voice-assistant/data/drift/<time>/.
# A file that matches the release tried last (STATE, written even when its deploy failed) or the
# car's last deploy is that release's own file, left by a failed or partial deploy, not a hand edit.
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
[ -n "$PREV" ] || PREV=$(cut -d" " -f1 "$STATE" 2>/dev/null)   # before ISTATE was first written
TRIED=$(cut -d" " -f1 "$STATE" 2>/dev/null)
git cat-file -e "$TRIED" 2>/dev/null || TRIED=
CAR_HAD=$(cut -d" " -f1 "$CAR_STATE" 2>/dev/null)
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
  for f in $(git ls-tree -r --name-only "$PREV" car/ | sed 's|^car/||'); do
    [ -f "$HOME/sunday-car/$f" ] || continue
    keep_drift "car/$f" "$HOME/sunday-car/$f" "car/$f" "car-$(echo "$f" | tr / -).diff"
  done
  [ -d "$DRIFT" ] && echo "$DRIFT" >> "$DRIFT_UNREAD"
fi
# A deploy that fails after deploy-server.sh began changing the host's files (it makes COPIED
# there) leaves new files on disk and maybe a broken server running. rollback() deploys the last
# installed release, ISTATE's commit, again from a worktree of its own, through the same checks;
# ISTATE stays on it. The run still raises the failed deploy, and says whether the rollback held.
COPIED=$HOME/routine-logs/voice-deploy.copied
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
  if sh "$ROLLBACK_TREE/deploy/.autodeploy.sh"; then rolled=0; else rolled=1; fi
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
  # The deploy gates on the conversation replay's code checks; the model-judged replay runs after it and only
  # reports, since its judge flips a case now and then.
  sed 's/VoiceServer.test.py replay ||/VoiceServer.test.py replay --offline ||/' deploy/deploy-server.sh > deploy/.autodeploy.sh
  grep -q 'VoiceServer.test.py replay --offline ||' deploy/.autodeploy.sh \
    || echo "$(date -Is) deploy-server.sh no longer has the replay line, so this deploy isn't using --offline"
  rm -f "$COPIED"
  if DEPLOY_COPIED=$COPIED sh deploy/.autodeploy.sh; then
    installed=1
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
  else
    # Not retried until main moves again (or --force), so a broken commit isn't redeployed every run.
    installed=
    echo "$WANT" > "$STATE"
    echo "$(date -Is) deploy FAILED for $WANT; the running server is whatever the failed step left"
    WHY="deploy FAILED for $WANT"
    if [ -e "$COPIED" ]; then
      rollback && WHY="$WHY; the last installed release $(echo "$GOOD" | cut -c1-7) was put back" \
        || WHY="$WHY, and putting back the last installed release failed too, so Sunday may be running the broken files"
    fi
  fi
  rm -f "$COPIED"
  rm -f deploy/.autodeploy.sh
else
  installed=1      # the running server already is this release's server/
  echo "$WANT" > "$STATE"
  echo "$WANT" > "$ISTATE"
  echo "$(date -Is) deployed $WANT (the server's code didn't move, so the server wasn't touched)"
  DID="deployed $(echo "$WANT" | cut -c1-7); the server's code didn't move, so the server wasn't touched"
fi
if [ -f deploy/deploy-car.sh ]; then
  sh deploy/deploy-car.sh && echo "$WANT" > "$HOME/voice-assistant/data/car-deployed.sha" || WHY="${WHY:-deploy-car.sh failed for $WANT}"
fi
# The ~/bin jobs call server/ code by path, so update them only when this release's server/ was
# installed. Copies are moved in by rename, so this running script finishes on the old file.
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
