#!/usr/bin/env bash
# The design upkeep routine: one careful improvement a day to Sunday's design system (design/) and
# the apps built on it (popup/, clients/ios/), landed on develop. Installed at
# /home/sunday/bin/design-upkeep-run.sh and fired by cron:
#
#   30 4 * * *  flock -n /home/sunday/routine-logs/design-upkeep.lock /home/sunday/bin/design-upkeep-run.sh
#
# It works in its own clone at /home/sunday/work/sunday-design, reset to develop every run, and
# installs itself again from that develop. One Claude turn follows ops/design-upkeep.prompt.md,
# makes one change, checks it in ops/popup-preview/, writes the commit's subject and body to
# .design-upkeep/commit.txt and ends on a ROUTINE-STATUS line; it never commits. This script keeps
# the change to the folders the routine owns (OWNED), checks the code still parses, and lands it on
# develop: a branch, a pull request, a squash merge.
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
CONFIG=/home/sunday/bin/mtoa_config.py
MAIL_CRED=$(python3 "$CONFIG" get notify.mail_credential resend-api-key)
[ -n "$MAIL_CRED" ] || MAIL_CRED=resend-api-key
MODEL=${ROUTINE_MODEL:-claude-opus-5-5}
CLAUDE=$(command -v claude || echo /usr/bin/claude)
LIMIT=${ROUTINE_LIMIT:-3600}
# What the routine may change. Anything else the turn touched is put back before the commit.
# The popup's page scripts, checked with node --check below.
PAGE_JS="popup/views/popups/PopupView.js popup/views/home/HomeView.js popup/views/conversations/ConversationsView.js popup/views/routines/RoutinesView.js popup/views/operations/OperationsView.js popup/views/settings/SettingsView.js popup/views/popups/parts/popupStartHelpers.js popup/components/drawings/DrawingParts.js"
OWNED="popup/styles/app.css popup/views/popups/PopupView.html $PAGE_JS ops/popup-preview design clients/ios/Sunday clients/ios/Shared clients/ios/SundayWidgets"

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

# Every way out: the status line for routine-deliver, the status file, one history line, and
# the log kept as the latest.
finish() {
  local code=$1 word=$2 summary=$3
  grep -q '^ROUTINE-STATUS:' "$LOG" 2>/dev/null && sed -i '/^ROUTINE-STATUS:/d' "$LOG"
  echo "ROUTINE-STATUS: $word $summary" >> "$LOG"
  write_status "$code" "$summary"
  printf '%s  %s  %s\n' "$(date -u +%Y-%m-%d)" "$word" "$summary" >> "$HISTORY"
  ln -sfn "$LOG" "$LOGS/$ID-latest.log"
  find "$LOGS" -name "$ID-2*.log" -mtime +21 -delete
  [ "$code" -ne 0 ] || [ "$word" = attention ] && deliver "$code"
  exit "$code"
}

say() { printf '%s  %s\n' "$(date -u +%H:%M:%SZ)" "$*" >> "$LOG"; }

# ---------------------------------------------------------------- the clone, at develop

if [ ! -d "$WORK/.git" ]; then
  mkdir -p "$(dirname "$WORK")"
  git clone -q "https://github.com/$REPO.git" "$WORK" >> "$LOG" 2>&1 || finish 1 attention "the Sunday repository could not be cloned"
fi
cd "$WORK" || finish 1 attention "no clone at $WORK"
git fetch -q --prune origin >> "$LOG" 2>&1 || finish 1 attention "could not fetch the Sunday repository"
BRANCH="design/upkeep-$(date +%Y-%m-%d)"
git checkout -q -B "$BRANCH" origin/develop >> "$LOG" 2>&1 && git reset -q --hard origin/develop && git clean -fdqx -e node_modules \
  || finish 1 attention "could not reset the clone to develop"
grep -qx '.design-upkeep/' .git/info/exclude 2>/dev/null || echo '.design-upkeep/' >> .git/info/exclude
mkdir -p .design-upkeep

# Installed again from the develop just reset to. It lands by rename, which leaves the copy of
# this script bash is reading untouched.
if [ -f ops/design-upkeep-run.sh ]; then
  { cp ops/design-upkeep-run.sh /home/sunday/bin/.design-upkeep-run.sh && chmod 755 /home/sunday/bin/.design-upkeep-run.sh \
    && mv /home/sunday/bin/.design-upkeep-run.sh /home/sunday/bin/design-upkeep-run.sh; } >> "$LOG" 2>&1 \
    || say "could not reinstall design-upkeep-run.sh from develop"
fi
[ -f ops/design-upkeep.prompt.md ] || finish 1 attention "develop has no ops/design-upkeep.prompt.md"

# ---------------------------------------------------------------- the turn

{
  printf '[SCHEDULED TASK %s]\n\n' "$ID"
  cat ops/design-upkeep.prompt.md
  printf '\n\n## This routine, the last two weeks\n\n```\n'
  tail -n 14 "$HISTORY" 2>/dev/null || true
  printf '```\n\n## Design changes on develop, the last three weeks\n\n```\n'
  git log origin/develop --since="21 days ago" --date=short --format='%ad  %s' -- popup/styles/app.css popup/views/popups/PopupView.html popup/views/popups/PopupView.js popup/views/home/HomeView.js popup/views/conversations/ConversationsView.js popup/views/routines/RoutinesView.js popup/views/operations/OperationsView.js popup/views/settings/SettingsView.js popup/views/popups/parts/popupStartHelpers.js design clients/ios | head -40
  printf '```\n\nToday is %s. You are in %s, on the branch %s, at develop.\n' "$(date +%A,\ %B\ %-d,\ %Y)" "$WORK" "$BRANCH"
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
  git reset -q --hard origin/develop && git clean -fdq
  finish 0 ok "Nothing changed today${TOLD:+: $TOLD}"
fi

# ---------------------------------------------------------------- what changed, kept to its folders

# A commit the turn made anyway is folded back into the working tree, so the checks below see it all.
if [ "$(git rev-list --count origin/develop..HEAD)" -gt 0 ]; then
  git reset -q --soft origin/develop
fi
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
  # shellcheck disable=SC2086
  git restore --staged --worktree -- $STRAY 2>> "$LOG"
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

# ---------------------------------------------------------------- land it on develop

SUBJECT=$(head -n 1 .design-upkeep/commit.txt 2>/dev/null | sed 's/[[:space:]]*$//')
BODY=$(tail -n +3 .design-upkeep/commit.txt 2>/dev/null)
[ -n "$SUBJECT" ] || SUBJECT="Refine Sunday's design"
[ -n "$BODY" ] || BODY="${TOLD:-One design improvement from the daily design upkeep.}"
NAME=$(python3 "$CONFIG" get user.git_name)
EMAIL=$(python3 "$CONFIG" get user.git_email)

git add -A -- $OWNED
git -c user.name="$NAME" -c user.email="$EMAIL" commit -q -m "$SUBJECT" -m "$BODY" >> "$LOG" 2>&1 \
  || finish 1 attention "the design change could not be committed"
git diff --stat origin/develop..HEAD >> "$LOG"
if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
  git branch -m "$BRANCH-$(git rev-parse --short HEAD)" && BRANCH=$(git rev-parse --abbrev-ref HEAD)
fi
git push -q -u origin "$BRANCH" >> "$LOG" 2>&1 || finish 1 attention "the design branch could not be pushed"
URL=$(gh pr create --repo "$REPO" --base develop --head "$BRANCH" --title "$SUBJECT" \
  --body "$BODY

From the daily design upkeep on the Core." 2>> "$LOG") || finish 1 attention "the pull request for $BRANCH could not be opened"
say "opened $URL"
# Checks are waited on where the repository has any.
CHECKS=$(gh pr checks "$URL" --watch 2>&1)
CHECKED=$?
printf '%s\n' "$CHECKS" >> "$LOG"
if [ "$CHECKED" -ne 0 ]; then
  if grep -q 'no checks reported' <<< "$CHECKS"; then
    say "no checks on $URL"
  elif grep -qE $'\t(fail|cancel)(\t|$)' <<< "$CHECKS"; then
    say "checks failed on $URL"
    finish 1 attention "checks failed on $URL, so it was not merged"
  else
    say "checks on $URL could not be read (exit $CHECKED)"
  fi
fi
if ! gh pr merge "$URL" --squash --delete-branch >> "$LOG" 2>&1; then
  finish 0 attention "the design change is open as $URL but could not be merged"
fi
git checkout -q --detach origin/develop 2>/dev/null
git branch -D "$BRANCH" >/dev/null 2>&1
finish 0 ok "$SUBJECT"
