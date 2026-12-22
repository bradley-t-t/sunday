#!/usr/bin/env bash
# Keeps Claude Code current on the Pi. claude-upkeep-run.sh, in the intelligence repo, runs it four times
# a day. Claude Code updates itself only inside an interactive session, and nearly every one here is headless.
set -uo pipefail

CLAUDE=$HOME/.local/bin/claude
LOCK=$HOME/routine-logs/claude-update.lock
LOG=$HOME/routine-logs/claude-update.log

mkdir -p $HOME/routine-logs
exec 9>"$LOCK" || exit 0
flock -n 9 || exit 0

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

if [ -f "$LOG" ] && [ "$(wc -l < "$LOG")" -gt 2000 ]; then
  tail -n 500 "$LOG" > "$LOG.trim" && mv "$LOG.trim" "$LOG"
fi

export PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin

before=$("$CLAUDE" --version 2>/dev/null | awk '{print $1}')
out=$(timeout 600 "$CLAUDE" update 2>&1 < /dev/null)
rc=$?
after=$("$CLAUDE" --version 2>/dev/null | awk '{print $1}')

if [ "$rc" -eq 0 ] && [ -n "$after" ]; then
  printf '%s  ok  %s -> %s\n' "$(now)" "${before:-unknown}" "$after" >> "$LOG"
  exit 0
fi
printf '%s  FAILED rc=%s  %s -> %s  %s\n' "$(now)" "$rc" "${before:-unknown}" "${after:-unknown}" \
  "$(printf '%s' "$out" | tr '\n' ' ' | cut -c1-400)" >> "$LOG"
exit 1
