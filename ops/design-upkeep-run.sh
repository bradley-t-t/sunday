#!/usr/bin/env bash
# The Claude turn fixes one Reactor fault or nothing and never commits; this script limits it to
# OWNED, measures each change, has a separate judge review the shots, and lands it through SHIP.md.
set -uo pipefail

ID=design-upkeep
REPO=bradley-t-t/sunday
WORK=/home/sunday/work/sunday-design
LOGS=/home/sunday/routine-logs
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
LOG="$LOGS/$ID-$STAMP.log"
HISTORY="$LOGS/$ID-history.log"
# Runs are numbered in the history (#N), so the count survives the 60-line cap. Every 7th run is a removal run.
PRIOR=$(tail -n 1 "$HISTORY" 2>/dev/null | sed -n 's/^[0-9-]*  [a-z]*  #\([0-9]*\)  .*/\1/p')
[ -n "$PRIOR" ] || PRIOR=0
RUN=$((PRIOR + 1))
REMOVAL=
[ $((PRIOR % 7)) -eq 6 ] && REMOVAL=1
BADCOPY=
VERDICT=-   # the judge's verdict for the history line: pass, fail, timeout, none, or - when no judge ran
CONFIG=/home/sunday/bin/owner_config.py
MODEL=${ROUTINE_MODEL:-opus}
CLAUDE=$(command -v claude || echo /usr/bin/claude)
# Off: the local model ends this run on "ok" with "Nothing changed today" without finding a fault.
export LOCAL_FIRST=off
LIMIT=${ROUTINE_LIMIT:-3600}
# What the routine may change. Anything else the turn touched is put back before the commit.
# The scripts are checked with node --check below.
PAGE_JS="popup/components/drawings/ReactorParts.js popup/views/popups/PopupView.js popup/utils/circumstances/CircumstanceUtility.js"
OWNED="popup/views/popups/PopupView.html $PAGE_JS ops/popup-preview/preview.html .agents/Design.md"

mkdir -p "$LOGS"
set -a
[ -r /home/sunday/.claude/config/machine.env ] && . /home/sunday/.claude/config/machine.env
set +a

write_status() {
  python3 - "$ID" "$1" "$LOG" "${2:-}" <<'PY'
import json, os, sys, time
routine, status, log, summary = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
path = os.path.join(os.path.dirname(log), routine + ".status.json")
rec = {"routine": routine, "exit": status, "at": time.time(), "log": os.path.basename(log)}
if summary:
    rec["summary"] = summary[:600]
json.dump(rec, open(path, "w"))
PY
}

deliver() {
  python3 /home/sunday/bin/routine-deliver.py "$ID" "$1" "$LOG" 2>&1 \
    | sed "s|^|$(date -u +%Y-%m-%dT%H:%M:%SZ)  $ID  |" >> "$LOGS/deliver.log"
}

# Every way out: the status line for routine-deliver, the status file, one history line (with the
# run's number and the judge's verdict; the newest 60 are kept), and the log kept as the latest.
finish() {
  local code=$1 word=$2 summary=$3
  if [ -n "$BADCOPY" ]; then word=attention; summary="$BADCOPY; $summary"; fi
  grep -q '^ROUTINE-STATUS:' "$LOG" 2>/dev/null && sed -i '/^ROUTINE-STATUS:/d' "$LOG"
  echo "ROUTINE-STATUS: $word $summary" >> "$LOG"
  write_status "$code" "$summary"
  printf '%s  %s  #%s  judge:%s  %s\n' "$(date -u +%Y-%m-%d)" "$word" "$RUN" "$VERDICT" "$summary" >> "$HISTORY"
  tail -n 60 "$HISTORY" > "$HISTORY.new" && mv "$HISTORY.new" "$HISTORY"
  ln -sfn "$LOG" "$LOGS/$ID-latest.log"
  find "$LOGS" -name "$ID-2*.log" -mtime +21 -delete
  [ "$code" -ne 0 ] || [ "$word" = attention ] && deliver "$code"
  exit "$code"
}

say() { printf '%s  %s\n' "$(date -u +%H:%M:%SZ)" "$*" >> "$LOG"; }

if [ ! -d "$WORK/.git" ]; then
  mkdir -p "$(dirname "$WORK")"
  git clone -q "https://github.com/$REPO.git" "$WORK" >> "$LOG" 2>&1 || finish 1 attention "the Sunday repository could not be cloned"
fi
cd "$WORK" || finish 1 attention "no clone at $WORK"
# Git hooks never run here: any hook left in the clone is removed before the first git command
# that could fire one, and the commit below skips hooks altogether.
find .git/hooks -type f ! -name '*.sample' -delete 2>/dev/null
git fetch -q --prune origin >> "$LOG" 2>&1 || finish 1 attention "could not fetch the Sunday repository"
BRANCH="design/upkeep-$(date +%Y-%m-%d)"
git checkout -q -B "$BRANCH" origin/main >> "$LOG" 2>&1 && git reset -q --hard origin/main && git clean -fdqx -e node_modules \
  || finish 1 attention "could not reset the clone to main"
grep -qx '.design-upkeep/' .git/info/exclude 2>/dev/null || echo '.design-upkeep/' >> .git/info/exclude
mkdir -p .design-upkeep

# Reinstall by rename so bash keeps reading the old file; a newer copy runs once in its place
# (DESIGN_UPKEEP_REEXEC prevents a loop). A copy that doesn't parse is never installed.
if [ -f ops/design-upkeep-run.sh ] && ! bash -n ops/design-upkeep-run.sh 2>> "$LOG"; then
  BADCOPY="main's design-upkeep-run.sh does not parse, so the installed copy ran"
  say "$BADCOPY"
elif [ -f ops/design-upkeep-run.sh ]; then
  CHANGED=
  cmp -s ops/design-upkeep-run.sh /home/sunday/bin/design-upkeep-run.sh || CHANGED=1
  if { cp ops/design-upkeep-run.sh /home/sunday/bin/.design-upkeep-run.sh && chmod 755 /home/sunday/bin/.design-upkeep-run.sh \
    && mv /home/sunday/bin/.design-upkeep-run.sh /home/sunday/bin/design-upkeep-run.sh; } >> "$LOG" 2>&1; then
    if [ -n "$CHANGED" ] && [ -z "${DESIGN_UPKEEP_REEXEC:-}" ]; then
      say "main has a new design-upkeep-run.sh; running it in place of this copy"
      DESIGN_UPKEEP_REEXEC=1 exec /home/sunday/bin/design-upkeep-run.sh
    fi
  else
    say "could not reinstall design-upkeep-run.sh from main"
  fi
fi
[ -f tools/constants/designs/DesignUpkeepPrompt.txt ] || finish 1 attention "main has no tools/constants/designs/DesignUpkeepPrompt.txt"
# The stop list holds at most 20 lines below its rule; a longer one needs a person to prune it.
STOP_LINES=$(sed '1,/^---$/d' tools/constants/designs/DesignUpkeepStopList.txt 2>/dev/null | grep -c '[^[:space:]]')
[ "$STOP_LINES" -le 20 ] || finish 0 attention "the stop list has $STOP_LINES lines, over its cap of 20"

# A kind is on the stop list because the judge, who only reads, could not confirm its fault, so this routine never fixes
# it. Each line gets one ticket, for a worker that can run the code and measure. The newest date on the line is part of
# the title, so a fault refused again after its ticket closed gets another.
TICKETS=/home/sunday/bin/tickets
# One ticket for a fault the pictures can't show, unless one in the state $1 already has $2 in its title: $3 is the
# mark its title ends with, $4 what is known about it, $5 what else the worker does.
raise_unseen() {
  local held
  held=$("$TICKETS" issue list --state "$1" --search "in:title \"$2\"" --limit 1 --json number </dev/null 2>> "$LOG") || return 1
  [ "$held" = "[]" ] || return 0
  "$TICKETS" issue create --label tooling \
    --title "Sunday's look: a fault the design judge cannot see $3" \
    --body "The daily design upkeep can't land this, because its judge sees only pictures and the diff:

$4

Find out whether the fault is real by running the code in $REPO and measuring it, for example with the preview page in ops/popup-preview in a headless browser. If it is real, fix it by pull request with the figure before and after. The look is signed off: the pictures of every circumstance in light and dark stay the same, and ops/popup-preview/shot.sh jumps stays under its limit. $5" \
    </dev/null >> "$LOG" 2>&1
}
RAISED=0
while IFS= read -r STOPPED; do
  FAULT="design:${STOPPED%%:*}"
  LAST=$(grep -oE '20[0-9]{2}-[0-9]{2}-[0-9]{2}' <<< "$STOPPED" | sort | tail -n 1)
  FAULT="($FAULT${LAST:+ $LAST})"
  if raise_unseen all "$FAULT" "$FAULT" "$STOPPED" "Take the line out of tools/constants/designs/DesignUpkeepStopList.txt in the same pull request, or in one of its own when main already holds the fix. If the fault was never real, close this with what was measured and leave the line."; then
    RAISED=$((RAISED + 1))
  else
    BADCOPY="${BADCOPY:+$BADCOPY; }no ticket could be opened for the stop-listed fault $FAULT"
  fi
done < <(sed '1,/^---$/d' tools/constants/designs/DesignUpkeepStopList.txt 2>/dev/null | grep '[^[:space:]]')
say "stop-listed faults with a ticket: $RAISED of $STOP_LINES"

{
  printf '[SCHEDULED TASK %s]\n\n' "$ID"
  cat tools/constants/designs/DesignUpkeepPrompt.txt
  printf '\n\n## This routine, the last two weeks\n\n```\n'
  tail -n 14 "$HISTORY" 2>/dev/null || true
  printf '```\n\n## The stop list: kinds of change the judge keeps refusing\n\n'
  cat tools/constants/designs/DesignUpkeepStopList.txt 2>/dev/null || echo "(none yet)"
  printf '\n\n## Design changes on main, the last three weeks\n\n```\n'
  git log origin/main --since="21 days ago" --date=short --format='%ad  %s' -- $OWNED | head -40
  printf '```\n\n'
  [ -z "$REMOVAL" ] || printf '## Today is a removal run\n\nToday remove one thing (dead code, a duplicate line); add nothing. The judge fails anything added.\n\n'
  printf 'Today is %s. You are in %s, on the branch %s, at main.\n' "$(date +%A,\ %B\ %-d,\ %Y)" "$WORK" "$BRANCH"
} > "$LOGS/$ID.prompt"

START_EPOCH=$(date +%s)
export ROUTINE_LIMIT="$LIMIT" ROUTINE_START_EPOCH="$START_EPOCH" ROUTINE_DEADLINE_EPOCH=$(( START_EPOCH + LIMIT ))
say "turn starting ($MODEL, limit ${LIMIT}s)"
timeout "$LIMIT" "$CLAUDE" -p --model "$MODEL" --dangerously-skip-permissions \
  < "$LOGS/$ID.prompt" >> "$LOG" 2>&1
STATUS=$?
say "turn ended ($STATUS) after $(( $(date +%s) - START_EPOCH ))s"

LINE=$(grep '^ROUTINE-STATUS:' "$LOG" | tail -n 1 | sed 's/^ROUTINE-STATUS:[[:space:]]*//')
WORD=${LINE%% *}
TOLD=${LINE#"$WORD"}
TOLD=${TOLD# }
if [ "$STATUS" -ne 0 ] && [ -z "$LINE" ]; then
  finish "$STATUS" attention "the design turn ended without saying how it went (exit $STATUS)"
fi
if [ "$WORD" = attention ]; then
  finish 0 attention "${TOLD:-the design turn needs a person}"
fi
# A real fault the pictures can't show: the judge could only refuse the fix, so it goes to a worker that can measure
# it. One ticket is open per kind at a time, and the kind is in the history line for the next turns to read.
if [ "$WORD" = unseen ]; then
  git reset -q --hard origin/main && git clean -fdq
  UNSEEN=$(tr 'A-Z-' 'a-z ' <<< "${TOLD%%:*}" | sed -nE 's/^ *([a-z]+( [a-z]+){1,3}) *$/\1/p')
  [ -n "$UNSEEN" ] && [ "$TOLD" != "${TOLD#*:}" ] \
    || finish 0 attention "the design turn found a fault it cannot land but did not name its kind: $TOLD"
  raise_unseen open "(design:$UNSEEN" "(design:$UNSEEN $(date +%Y-%m-%d))" "$TOLD" \
    "If the fault was never real, close this with what was measured." \
    || finish 0 attention "no ticket could be opened for a fault the judge cannot see: $TOLD"
  finish 0 ok "handed to a worker that can measure it: (kind: $UNSEEN)${TOLD#*:}"
fi
if [ "$WORD" = nothing ]; then
  git reset -q --hard origin/main && git clean -fdq
  finish 0 ok "Nothing changed today${TOLD:+: $TOLD}"
fi

# Undo any commits or staging the turn made but keep its edits, so the checks see everything and
# only OWNED gets staged into the one commit this script makes.
git symbolic-ref HEAD "refs/heads/$BRANCH" && git reset -q origin/main \
  || finish 1 attention "could not put the clone back on $BRANCH at main"
owned() {
  local o
  case "$1" in .design-upkeep/*|ops/popup-preview/out/*) return 0 ;; esac
  for o in $OWNED; do
    case "$1" in "$o"|"$o"/*) return 0 ;; esac
  done
  return 1
}
STRAY=$(git status --porcelain --untracked-files=all | awk '{print $NF}' | while read -r f; do owned "$f" || echo "$f"; done)
if [ -n "$STRAY" ]; then
  say "put back, outside what this routine owns: $(echo $STRAY)"
  # Restore tracked strays and clean untracked ones apart: one untracked path stops a whole restore.
  # shellcheck disable=SC2086
  TRACKED=$(git ls-files -- $STRAY)
  # shellcheck disable=SC2086
  [ -z "$TRACKED" ] || git restore --worktree -- $TRACKED 2>> "$LOG"
  # shellcheck disable=SC2086
  git clean -fdq -- $STRAY 2>> "$LOG"
fi
rm -rf ops/popup-preview/out

if [ -z "$(git status --porcelain --untracked-files=all -- $OWNED)" ]; then
  finish 0 ok "Nothing changed today${TOLD:+: $TOLD}"
fi

BROKE=
for f in $PAGE_JS; do
  [ -f "$f" ] && ! node --check "$f" >> "$LOG" 2>&1 && BROKE="$BROKE $f"
done
if [ -n "$BROKE" ]; then
  git diff >> "$LOG"
  finish 1 attention "the design change did not parse, so nothing landed:$BROKE"
fi

# Every circumstance still turns into every other one without a cut. Main's own measure, on the
# change's Reactor, so the turn can't loosen it.
MEASURE=$(mktemp -d "${TMPDIR:-/tmp}/$ID-jumps.XXXXXX") || finish 1 attention "no temporary folder for the measure"
git archive origin/main ops/popup-preview | tar -x -C "$MEASURE"
mkdir -p "$MEASURE/popup/components" && cp -R popup/components/. "$MEASURE/popup/components/"
JUMPS=$(timeout 1200 bash "$MEASURE/ops/popup-preview/shot.sh" jumps 2>> "$LOG")
JUMPED=$?
rm -rf "$MEASURE"
say "jumps: ${JUMPS:-not measured}"
[ -n "$JUMPS" ] || finish 1 attention "the changes between circumstances could not be measured, so nothing landed"
if [ "$JUMPED" -ne 0 ]; then
  git reset -q --hard origin/main && git clean -fdq
  finish 0 ok "refused: a circumstance would cut to another ($JUMPS)"
fi

# A removal run may only take away: a diff that adds more lines than it removes is refused here,
# by count, before the judge is asked.
if [ -n "$REMOVAL" ]; then
  git add -A -- $OWNED
  read -r ADDED REMOVED < <(git diff --cached --numstat origin/main | awk '{a+=$1; r+=$2} END {print a+0, r+0}')
  if [ "$ADDED" -gt "$REMOVED" ]; then
    VERDICT=none
    git reset -q --hard origin/main && git clean -fdq
    finish 0 ok "removal run refused: the change added $ADDED lines and removed $REMOVED"
  fi
fi

# A separate judge turn, with only Read, decides. Shots come from main's popup-preview so the maker
# can't fake them; any fail, timeout, unreadable answer or missing shot puts main back.
JUDGE_LIMIT=900
JROOT=$(mktemp -d "${TMPDIR:-/tmp}/$ID-judge.XXXXXX") || finish 1 attention "no temporary folder for the judge"
JDIR="$JROOT/judge"
JLOG="$JROOT/answer.txt"   # outside the judge's folder; kept in $LOG with a "judge| " prefix
# A second refusal of the same KIND not on the stop list prints STOP-LINE for the nightly routine
# review, which adds the kind to the stop list by pull request and keeps it on its waiting list
# until it is on main. Only a pull request changes the stop list.
KIND=
refuse() {
  local why=$2
  VERDICT=$1
  rm -rf "$JROOT"
  git reset -q --hard origin/main && git clean -fdq
  if [ -n "$KIND" ]; then
    why="(kind: $KIND) $why"
    if grep -F 'judge:fail' "$HISTORY" 2>/dev/null | grep -qF "(kind: $KIND)" \
       && ! grep -qiF "$KIND" tools/constants/designs/DesignUpkeepStopList.txt 2>/dev/null; then
      # The proposal is nobody's to act on: the review reads STOP-LINE out of this log the same
      # night and lands it, so a refusal that names a repeated kind is the routine working, not a
      # run that needs a person.
      echo "STOP-LINE: $KIND" >> "$LOG"
      finish 0 ok "stop-list proposal: $KIND; judge refused: $why"
    fi
  fi
  # A real fail is the routine working. No verdict, a timeout or a shot that did not render is a
  # broken judge, which needs a person.
  [ "$VERDICT" = fail ] || finish 0 attention "judge refused: $why"
  finish 0 ok "judge refused: $why"
}
mkdir -p "$JROOT/before" "$JROOT/after/popup" "$JDIR/shots"
git archive origin/main popup ops/popup-preview | tar -x -C "$JROOT/before"
git archive origin/main ops/popup-preview | tar -x -C "$JROOT/after"
cp -R popup/. "$JROOT/after/popup/"
RENDERED=0
WANTED=4
for side in before after; do
  for theme in light dark; do
    PNG=$(bash "$JROOT/$side/ops/popup-preview/shot.sh" "$side-$theme" "$theme" 2>> "$LOG") \
      && [ -s "$PNG" ] && mv "$PNG" "$JDIR/shots/" && RENDERED=$((RENDERED + 1))
  done
done
[ "$RENDERED" -eq "$WANTED" ] || refuse none "only $RENDERED of $WANTED before-and-after shots rendered"
git add -A -- $OWNED
git diff --cached origin/main > "$JDIR/change.diff"
[ "$(wc -c < "$JDIR/change.diff")" -le 200000 ] || refuse none "the diff is over 200 KB, too big to judge"
head -n 1 .design-upkeep/commit.txt 2>/dev/null | cut -c1-100 > "$JDIR/subject.txt"
git show origin/main:tools/constants/designs/DesignUpkeepJudgePrompt.txt > "$JDIR/judge.md"
git show origin/main:tools/constants/designs/DesignUpkeepStopList.txt > "$JDIR/stop.md" 2>/dev/null || echo "(none)" > "$JDIR/stop.md"
# Every refusal the history still holds goes to the judge, so a second try at the same fault in new
# words or other files is named with the first KIND and the stop-list proposal below can match it.
grep -F '  judge:fail  ' "$HISTORY" 2>/dev/null \
  | sed -E 's/^([0-9-]+)  [a-z]+  #[0-9]+  judge:fail  judge refused: /\1  /' | cut -c1-400 > "$JROOT/refused.txt"
say "refused changes given to the judge: $(grep -c . "$JROOT/refused.txt")"
{
  cat "$JDIR/judge.md"
  [ -z "$REMOVAL" ] || printf '\n\n## This is a removal run\n\nThe change had to remove one thing and add nothing. Fail anything added.\n'
  printf '\n\n## The stop list\n\n'
  cat "$JDIR/stop.md"
  printf '\n\n## Changes refused before\n\n'
  if [ -s "$JROOT/refused.txt" ]; then
    printf 'Each line is an earlier refusal from the history: its KIND, when one was named, then why.\n'
    printf 'If today'"'"'s change tries to fix the same fault or makes the same kind of change as one of\n'
    printf 'these, even in other files or other words, fail it and copy that KIND word for word.\n\n```\n'
    cat "$JROOT/refused.txt"
    printf '```\n'
  else
    printf '(none in the history)\n'
  fi
  printf '\n\n## The commit subject\n\n'
  cat "$JDIR/subject.txt"
  printf '\n\n## The diff\n\nIn change.diff in this folder; read all of it.\n\n## The screenshots\n\n'
  printf 'In shots/ in this folder. before-* is main, after-* is the change.\n\n'
  (cd "$JDIR" && ls shots/*.png)
} > "$JDIR/prompt.md"
say "judge starting ($MODEL, limit ${JUDGE_LIMIT}s)"
# The claude CLI has no working-directory flag, so cd first. --safe-mode and --restricted drop all
# settings, CLAUDE.md, skills and hooks and keep file tools inside the folder.
# LOCAL_FIRST=off: a text model can't see the screenshots, it would be judging its own work, and its try
# would use up all of JUDGE_LIMIT.
( cd "$JDIR" && LOCAL_FIRST=off timeout "$JUDGE_LIMIT" "$CLAUDE" -p --model "$MODEL" --safe-mode --restricted \
    --strict-mcp-config --tools Read --allowedTools Read --permission-prompts none \
    < prompt.md > "$JLOG" 2>> "$LOG" )
JSTATUS=$?
sed 's/^/judge| /' "$JLOG" >> "$LOG"
# The verdict is the answer's last non-empty line, read after trimming spaces and backticks, and
# it must be the only line anywhere that holds a verdict.
JLINE=$(grep -v '^[[:space:]]*$' "$JLOG" | tail -n 1 | sed -E 's/^[[:space:]`]+//; s/[[:space:]`]+$//')
JLINE=$(grep -E '^JUDGE: (pass|fail) ' <<< "$JLINE")
JWHY=$(sed -E 's/^JUDGE: (pass|fail) //' <<< "$JLINE")
say "judge ended ($JSTATUS): ${JLINE:-no verdict}"
[ "$JSTATUS" -eq 124 ] && refuse timeout "the judge gave no verdict within ${JUDGE_LIMIT}s"
[ "$JSTATUS" -eq 0 ] || refuse none "the judge ended without a clean finish (exit $JSTATUS)"
[ "$(grep -cE 'JUDGE: (pass|fail)' "$JLOG")" -le 1 ] || refuse none "mixed verdict: the judge's answer held more than one JUDGE line"
[ -n "$JLINE" ] || refuse none "the judge's last line was not a JUDGE verdict"
# One KIND line, read the same strict way, names the kind of change a fail was about. Case and
# hyphens are folded ("Per-frame reset" is "per frame reset"), so a kind is never lost to spelling.
if [ "$(grep -c 'KIND:' "$JLOG")" -eq 1 ]; then
  KIND=$(grep 'KIND:' "$JLOG" | sed -E 's/^[[:space:]`]+//; s/[[:space:]`]+$//' | tr 'A-Z-' 'a-z ' \
    | sed -E 's/^kind:/KIND:/; s/  +/ /g' | sed -nE 's/^KIND: ([a-z]+( [a-z]+){1,3})$/\1/p')
  [ -n "$KIND" ] || say "the judge's KIND line could not be read: $(grep 'KIND:' "$JLOG" | cut -c1-100)"
fi
case "$JLINE" in
  "JUDGE: fail"*) refuse fail "${JWHY:-no reason given}" ;;
esac
rm -rf "$JROOT"
VERDICT=pass

SUBJECT=$(head -n 1 .design-upkeep/commit.txt 2>/dev/null | sed 's/[[:space:]]*$//')
BODY=$(tail -n +3 .design-upkeep/commit.txt 2>/dev/null)
[ -n "$SUBJECT" ] || SUBJECT="Fix a fault in the Reactor"
[ -n "$BODY" ] || BODY="${TOLD:-One fault fixed by the daily design upkeep.}"
grep -q '^Why: ' <<< "$BODY" || BODY="Why: $BODY"
# The commit below skips the git hooks, so the line that says a system made it is asked of the hook here.
MADE_BY=$(sh "$HOME/.claude/hooks/git-commit-guard.sh" system-line)
[ -z "$MADE_BY" ] || BODY="$BODY

$MADE_BY"
NAME=$(python3 "$CONFIG" get user.git_name)
EMAIL=$(python3 "$CONFIG" get user.git_email)

git add -A -- $OWNED
git -c core.hooksPath=/dev/null -c user.name="$NAME" -c user.email="$EMAIL" commit -q -m "$SUBJECT" -m "$BODY" >> "$LOG" 2>&1 \
  || finish 1 attention "the design change could not be committed"
git diff --stat origin/main..HEAD >> "$LOG"
if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
  git branch -m "$BRANCH-$(git rev-parse --short HEAD)" && BRANCH=$(git rev-parse --abbrev-ref HEAD)
fi
git push -q -u origin "$BRANCH" >> "$LOG" 2>&1 || finish 1 attention "the design branch could not be pushed"
URL=$(gh pr create --repo "$REPO" --base main --head "$BRANCH" --title "$SUBJECT" \
  --body "$BODY" 2>> "$LOG") || finish 1 attention "the pull request for $BRANCH could not be opened"
say "opened $URL"
# The repository's check (.github/workflows/ci.yml) is waited on. It takes a few seconds to show
# up on a new pull request, so its absence is read again for up to two minutes before it counts.
for _ in $(seq 12); do
  CHECKS=$(gh pr checks "$URL" --watch 2>&1)
  CHECKED=$?
  grep -q 'no checks reported' <<< "$CHECKS" || break
  sleep 10
done
printf '%s\n' "$CHECKS" >> "$LOG"
if [ "$CHECKED" -ne 0 ]; then
  if grep -q 'no checks reported' <<< "$CHECKS"; then
    finish 0 attention "no check ever started on $URL, so it was left open"
  elif grep -qE $'\t(fail|cancel)(\t|$)' <<< "$CHECKS"; then
    say "checks failed on $URL"
    finish 1 attention "checks failed on $URL, so it was not merged"
  else
    finish 0 attention "the checks on $URL could not be read (exit $CHECKED), so it was left open"
  fi
fi
if ! gh pr merge "$URL" --squash --delete-branch >> "$LOG" 2>&1; then
  finish 0 attention "the design change is open as $URL but could not be merged"
fi
git checkout -q --detach origin/main 2>/dev/null
git branch -D "$BRANCH" >/dev/null 2>&1
finish 0 ok "$SUBJECT"
