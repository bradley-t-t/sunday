#!/bin/sh
# Runs on the Pi from the repo top (ops/voice-autodeploy.sh). Copies site/ into ~/live-agent, installs
# its service and restarts it when either changed. The prompts, live-agent.env and config.json there
# are private and stay as they are. A new copy that does not answer is taken out again. Exits non-zero
# when the service is not running this release.
DEST=$HOME/live-agent
UNIT=/etc/systemd/system/live-agent.service
answers() {
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    curl -sf -m 2 http://127.0.0.1:8793/healthz >/dev/null && return 0
    sleep 1
  done
  return 1
}
for f in instructions.md assist.md live-agent.env; do
  [ -f "$DEST/$f" ] || { echo "$(date -Is) site: $DEST/$f is missing"; exit 1; }
done
unit=$(mktemp)
sed -e "s|@USER@|$(id -un)|g" -e "s|@HOME@|$HOME|g" deploy/live-agent.service > "$unit"
if cmp -s site/LiveChatServer.py "$DEST/LiveChatServer.py" && cmp -s "$unit" "$UNIT"; then
  rm -f "$unit"
  exit 0
fi
old=$(mktemp -d)
cp -p "$DEST/LiveChatServer.py" "$old/code" 2>/dev/null
cp "$UNIT" "$old/unit" 2>/dev/null
cp site/LiveChatServer.py "$DEST/LiveChatServer.py" && sudo install -m644 "$unit" "$UNIT" \
  && sudo systemctl daemon-reload && sudo systemctl enable -q live-agent && sudo systemctl restart live-agent && answers
ok=$?
if [ $ok = 0 ]; then
  echo "$(date -Is) site: live-agent updated and answering"
else
  echo "$(date -Is) site: the new live-agent did not answer, so the last one is back"
  if [ -f "$old/code" ]; then cp -p "$old/code" "$DEST/LiveChatServer.py"; else rm -f "$DEST/LiveChatServer.py"; fi
  [ -f "$old/unit" ] && sudo install -m644 "$old/unit" "$UNIT"
  sudo systemctl daemon-reload; sudo systemctl restart live-agent
fi
rm -rf "$old" "$unit"
exit $ok
