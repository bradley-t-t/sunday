#!/bin/zsh
# Runs a command from SSH inside the Mac's logged-in GUI session, where the keychain and
# Xcode's Apple ID work, then prints its output.
set -eu
ID="com.taylorurl.gui-run.$$"
DIR=$(mktemp -d /tmp/gui-run.XXXXXX)
PLIST="$DIR/$ID.plist"
{
  print -r -- "#!/bin/zsh"
  print -r -- "cd ${(q)PWD}"
  print -r -- "${(j: :)${(q)@}} > ${(q)DIR}/out 2>&1"
  print -r -- "echo \$? > ${(q)DIR}/rc"
} > "$DIR/job.sh"
chmod +x "$DIR/job.sh"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$ID</string>
<key>ProgramArguments</key><array><string>/bin/zsh</string><string>$DIR/job.sh</string></array>
<key>RunAtLoad</key><true/>
<key>EnvironmentVariables</key><dict><key>HOME</key><string>$HOME</string><key>PATH</key><string>/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
</dict></plist>
PL
# Takes the job and its folder away however this ends, a caller that stops waiting included.
clean_up() {
  launchctl bootout "gui/$(id -u)/$ID" 2>/dev/null || true
  rm -rf "$DIR"
}
trap clean_up EXIT
trap "exit 129" HUP
trap "exit 130" INT
trap "exit 143" TERM
launchctl bootstrap "gui/$(id -u)" "$PLIST"
# An hour at most, so a job launchd never runs, or one that hangs, doesn't hold its caller forever.
WAITED=0
while [ ! -f "$DIR/rc" ]; do
  if [ "$WAITED" -ge 3600 ]; then
    echo "gui-run: no result after an hour, so the command was stopped" >&2
    if [ -f "$DIR/out" ]; then cat "$DIR/out"; fi
    exit 1
  fi
  sleep 1
  WAITED=$((WAITED + 1))
done
cat "$DIR/out"
exit "$(cat "$DIR/rc")"
