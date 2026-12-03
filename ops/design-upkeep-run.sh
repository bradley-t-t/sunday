#!/usr/bin/env bash
# The design upkeep routine: one careful improvement a day to Sunday's design system (design/) and
# the apps built on it (popup/, clients/ios/), landed on main. Installed at
# /home/sunday/bin/design-upkeep-run.sh and fired by cron:
#
#   30 4 * * *  flock -n /home/sunday/routine-logs/design-upkeep.lock /home/sunday/bin/design-upkeep-run.sh
#
# It works in its own clone at /home/sunday/work/sunday-design, reset to main every run, and
# installs itself again from that main. One Claude turn follows ops/design-upkeep.prompt.md,
# makes one change, checks it in ops/popup-preview/, writes the commit's subject and body to
# .design-upkeep/commit.txt and ends on a ROUTINE-STATUS line; it never commits. This script keeps
# the change to the folders the routine owns (OWNED), checks the code still parses, has a second
# turn that never saw the first judge the change from before-and-after shots, and lands it on
# main through SHIP.md: a branch, a pull request, its check, a squash merge. Landing on main is
# live on the Pi and the iPhone within a minute and on the Mac and the PC within three.
#
# The outcome goes to routine-logs/design-upkeep.status.json, one line per run to
# design-upkeep-history.log, and routine-deliver.py hears of a run that failed or needs a person.
set -uo pipefail

ID=design-upkeep
REPO=bradley-t-t/Sunday
WORK=/home/sunday/work/sunday-design
LOGS=/home/sunday/routine-logs
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
LOG="$LOGS/$ID-$STAMP.log"
HISTORY="$LOGS/$ID-history.log"
# Runs are numbered in the history (#N), so the count survives the 60-line cap; a history from
# before the numbers counts its lines. Every 7th run is a removal run.
PRIOR=$(tail -n 1 "$HISTORY" 2>/dev/null | sed -n 's/^[0-9-]*  [a-z]*  #\([0-9]*\)  .*/\1/p')
[ -n "$PRIOR" ] || { [ -f "$HISTORY" ] && PRIOR=$(wc -l < "$HISTORY" | tr -d ' ') || PRIOR=0; }
RUN=$((PRIOR + 1))
REMOVAL=
[ $((PRIOR % 7)) -eq 6 ] && REMOVAL=1
BADCOPY=
VERDICT=-   # the judge's verdict for the history line: pass, fail, timeout, none, or - when no judge ran
CONFIG=/home/sunday/bin/mtoa_config.py
MAIL_CRED=$(python3 "$CONFIG" get notify.mail_credential resend-api-key)
[ -n "$MAIL_CRED" ] || MAIL_CRED=resend-api-key
MODEL=${ROUTINE_MODEL:-claude-opus-5-5}
CLAUDE=$(command -v claude || echo /usr/bin/claude)
LIMIT=${ROUTINE_LIMIT:-3600}
# What the routine may change. Anything else the turn touched is put back before the commit.
# The popup's page scripts, checked with node --check below.
PAGE_JS="popup/views/popups/PopupView.js popup/views/home/HomeView.js popup/views/conversations/ConversationsView.js popup/views/routines/RoutinesView.js popup/views/operations/OperationsView.js popup/views/settings/SettingsView.js popup/views/popups/parts/PopupStart.js popup/components/drawings/DrawingParts.js"
OWNED="popup/styles/app.css popup/views/popups/PopupView.html $PAGE_JS ops/popup-preview design clients/ios/app clients/ios/app-group clients/ios/widgets"

mkdir -p "$LOGS"
set -a
[ -r /home/sunday/.claude/machine.env ] && . /home/sunday/.claude/machine.env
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
  /home/sunday/bin/with-credential.py "$MAIL_CRED"=RESEND_API_KEY \
    -- python3 /home/sunday/bin/routine-deliver.py "$ID" "$1" "$LOG" 2>&1 \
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

# Installed again from the main just reset to. It lands by rename, which leaves the copy of
# this script bash is reading untouched. When main's copy differs, the new copy is run once in
# place of this one (DESIGN_UPKEEP_REEXEC stops a second time), so a change lands the same night.
# A copy that does not parse is never installed: this copy runs on, and the run ends attention.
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
[ -f ops/design-upkeep.prompt.md ] || finish 1 attention "main has no ops/design-upkeep.prompt.md"
# The stop list holds at most 20 lines below its rule; a longer one needs a person to prune it.
STOP_LINES=$(sed '1,/^---$/d' ops/design-upkeep.stop.md 2>/dev/null | grep -c '[^[:space:]]')
[ "$STOP_LINES" -le 20 ] || finish 0 attention "the stop list has $STOP_LINES lines, over its cap of 20"

{
  printf '[SCHEDULED TASK %s]\n\n' "$ID"
  cat ops/design-upkeep.prompt.md
  printf '\n\n## This routine, the last two weeks\n\n```\n'
  tail -n 14 "$HISTORY" 2>/dev/null || true
  printf '```\n\n## The stop list: kinds of change the judge keeps refusing\n\n'
  cat ops/design-upkeep.stop.md 2>/dev/null || echo "(none yet)"
  printf '\n\n## Design changes on main, the last three weeks\n\n```\n'
  git log origin/main --since="21 days ago" --date=short --format='%ad  %s' -- popup/styles/app.css popup/views/popups/PopupView.html popup/views/popups/PopupView.js popup/views/home/HomeView.js popup/views/conversations/ConversationsView.js popup/views/routines/RoutinesView.js popup/views/operations/OperationsView.js popup/views/settings/SettingsView.js popup/views/popups/parts/PopupStart.js design clients/ios | head -40
  printf '```\n\n'
  [ -z "$REMOVAL" ] || printf '## Today is a removal run\n\nToday remove one thing (dead CSS, an unused token, a duplicate style); add nothing. The judge fails anything added.\n\n'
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
if [ "$WORD" = nothing ]; then
  git reset -q --hard origin/main && git clean -fdq
  finish 0 ok "Nothing changed today${TOLD:+: $TOLD}"
fi

# HEAD is put back on $BRANCH at main, whatever branch the turn left it on or committed to, and
# anything it committed or staged is unstaged and kept in the working tree. So the checks below see
# it all, only OWNED is ever staged again, and the one commit pushed is the script's own.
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
  # Tracked strays are restored and untracked ones cleaned, as two steps: one untracked path
  # would stop a single restore from putting back any of them.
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

# The code still parses: every script of the app, every JSON file of the design system, and every
# Swift file the turn touched at least balances its braces (there is no Swift compiler here).
BROKE=
for f in $PAGE_JS ops/popup-preview/mock.js ops/popup-preview/after.js; do
  [ -f "$f" ] && ! node --check "$f" >> "$LOG" 2>&1 && BROKE="$BROKE $f"
done
while read -r f; do
  [ -f "$f" ] || continue
  case "$f" in
    *.json) python3 -m json.tool "$f" > /dev/null 2>> "$LOG" || BROKE="$BROKE $f" ;;
    *.swift) python3 - "$f" <<'PY' >> "$LOG" 2>&1 || BROKE="$BROKE $f"
import re, sys
text = open(sys.argv[1]).read()
text = re.sub(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*[\s\S]*?\*/', "", text)
for a, b in ("{}", "()", "[]"):
    if text.count(a) != text.count(b):
        sys.exit(f"{sys.argv[1]}: {a}{b} do not balance")
PY
    ;;
  esac
done < <(git status --porcelain --untracked-files=all -- $OWNED | awk '{print $NF}')
if [ -n "$BROKE" ]; then
  git diff >> "$LOG"
  finish 1 attention "the design change did not parse, so nothing landed:$BROKE"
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

# A second turn, not the maker, decides whether the change lands. It runs in a fresh folder
# outside the clone, with only the Read tool and no project settings or CLAUDE.md, and that folder
# holds only: shots of main and of the change in both themes, the diff, the commit's subject, and
# the judge's prompt and stop list from main. Both sets of shots are drawn by main's
# ops/popup-preview, so a maker-edited preview cannot fake them. A fail, no answer, a timeout, an
# answer that cannot be read, or a shot that did not render all put main back.
JUDGE_LIMIT=900
JUDGE_TABS="home conversations routines activity settings"
JROOT=$(mktemp -d "${TMPDIR:-/tmp}/$ID-judge.XXXXXX") || finish 1 attention "no temporary folder for the judge"
JDIR="$JROOT/judge"
JLOG="$JROOT/answer.txt"   # outside the judge's folder; kept in $LOG with a "judge| " prefix
# The judge names the kind of change it fails (KIND). When the history already holds a refusal of
# that kind and the stop list doesn't name it, the run prints STOP-LINE and finishes attention, so
# a person or the nightly review sees it. Only a pull request changes the list itself.
KIND=
refuse() {
  local why=$2
  VERDICT=$1
  rm -rf "$JROOT"
  git reset -q --hard origin/main && git clean -fdq
  if [ -n "$KIND" ]; then
    why="(kind: $KIND) $why"
    if grep -F 'judge:fail' "$HISTORY" 2>/dev/null | grep -qF "(kind: $KIND)" \
       && ! grep -qiF "$KIND" ops/design-upkeep.stop.md 2>/dev/null; then
      echo "STOP-LINE: $KIND" >> "$LOG"
      finish 0 attention "stop-list proposal: $KIND; judge refused: $why"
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
for side in before after; do
  for tab in $JUDGE_TABS; do
    for theme in light dark; do
      PNG=$(bash "$JROOT/$side/ops/popup-preview/shot.sh" "$side-$tab-$theme" "tab=$tab" 400 640 "$theme" 2>> "$LOG") \
        && [ -s "$PNG" ] && mv "$PNG" "$JDIR/shots/" && RENDERED=$((RENDERED + 1))
    done
  done
done
WANTED=$(( $(wc -w <<< "$JUDGE_TABS") * 4 ))
[ "$RENDERED" -eq "$WANTED" ] || refuse none "only $RENDERED of $WANTED before-and-after shots rendered"
git add -A -- $OWNED
git diff --cached origin/main > "$JDIR/change.diff"
[ "$(wc -c < "$JDIR/change.diff")" -le 200000 ] || refuse none "the diff is over 200 KB, too big to judge"
head -n 1 .design-upkeep/commit.txt 2>/dev/null | cut -c1-100 > "$JDIR/subject.txt"
git show origin/main:ops/design-upkeep.judge.md > "$JDIR/judge.md"
git show origin/main:ops/design-upkeep.stop.md > "$JDIR/stop.md" 2>/dev/null || echo "(none)" > "$JDIR/stop.md"
{
  cat "$JDIR/judge.md"
  [ -z "$REMOVAL" ] || printf '\n\n## This is a removal run\n\nThe change had to remove one thing and add nothing. Fail anything added.\n'
  printf '\n\n## The stop list\n\n'
  cat "$JDIR/stop.md"
  printf '\n\n## The commit subject\n\n'
  cat "$JDIR/subject.txt"
  printf '\n\n## The diff\n\nIn change.diff in this folder; read all of it.\n\n## The screenshots\n\n'
  printf 'In shots/ in this folder. before-* is main, after-* is the change.\n\n'
  (cd "$JDIR" && ls shots/*.png)
} > "$JDIR/prompt.md"
say "judge starting ($MODEL, limit ${JUDGE_LIMIT}s)"
# The claude CLI has no working-directory flag, so the subshell starts it in the judge's folder.
# --safe-mode drops CLAUDE.md, skills, hooks and plugins; --restricted drops user and project
# settings and keeps the file tools inside that folder; --tools and --allowedTools leave only Read.
( cd "$JDIR" && timeout "$JUDGE_LIMIT" "$CLAUDE" -p --model "$MODEL" --safe-mode --restricted \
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
# One KIND line, read the same strict way, names the kind of change a fail was about.
if [ "$(grep -c 'KIND:' "$JLOG")" -eq 1 ]; then
  KIND=$(grep 'KIND:' "$JLOG" | sed -E 's/^[[:space:]`]+//; s/[[:space:]`]+$//' \
    | sed -nE 's/^KIND: ([a-z]+( [a-z]+){1,2})$/\1/p')
fi
case "$JLINE" in
  "JUDGE: fail"*) refuse fail "${JWHY:-no reason given}" ;;
esac
rm -rf "$JROOT"
VERDICT=pass

SUBJECT=$(head -n 1 .design-upkeep/commit.txt 2>/dev/null | sed 's/[[:space:]]*$//')
BODY=$(tail -n +3 .design-upkeep/commit.txt 2>/dev/null)
[ -n "$SUBJECT" ] || SUBJECT="Refine Sunday's design"
[ -n "$BODY" ] || BODY="${TOLD:-One design improvement from the daily design upkeep.}"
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
  --body "$BODY

From the daily design upkeep on the Core." 2>> "$LOG") || finish 1 attention "the pull request for $BRANCH could not be opened"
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
