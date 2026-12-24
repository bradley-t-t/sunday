#!/bin/sh
# Install the Sunday agent on the cube and make it the only application there.
set -e
cd "$(dirname "$0")/.."
# The server is the host's LAN address and voice port from the owner's profile.
HOST=$(python3 server/constants/profiles/OwnerConfig.py get host.lan_ip "$(python3 server/constants/profiles/OwnerConfig.py get host.lan_name localhost)")
PORT=$(python3 server/constants/profiles/OwnerConfig.py get host.voice_port 8794)
[ -n "$HOST" ] && [ -n "$PORT" ] || { echo "no server address for the cube: check host.lan_ip and host.voice_port in the profile" >&2; exit 1; }
SERVER="ws://$HOST:$PORT"

size() { echo $(($(wc -c < "$1"))); }
# put <file> <path on the cube> <mode>: replaced in one step, and only once it has arrived whole.
put() {
  new="${2%/*}/.${2##*/}.new"
  ssh cube "cat > $new && [ \$(wc -c < $new) -eq $(size "$1") ] && chmod $3 $new && mv -f $new $2" < "$1"
}

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
# The new agent goes to a folder the cube isn't running from, and swap-agent.sh changes over once all of it is there.
for f in cube/SundayCube.py $(git ls-files 'cube/*/*.py') cube/lib/*; do echo "$f ${f#cube/}"; done > "$TMP/sources"
for f in cube/constants/wakes/* popup/constants/wake-words/*; do echo "$f wake/${f##*/}"; done >> "$TMP/sources"
while read -r from to; do echo "$(size "$from") $to"; done < "$TMP/sources" > "$TMP/files"
KB=$(awk '{ kb += int($1 / 1024) + 4 } END { print kb }' "$TMP/files")
NEXT=$(ssh cube "sh -s prepare $KB" < deploy/cube/swap-agent.sh)
[ -n "$NEXT" ] || { echo "the cube named no folder for the new agent" >&2; exit 1; }
while read -r from to; do
  ssh cube "mkdir -p /data/sunday/$NEXT/$(dirname "$to") && cat > /data/sunday/$NEXT/$to" < "$from"
done < "$TMP/sources"
ssh cube "cat > /data/sunday/$NEXT/files" < "$TMP/files"
# The settings are only installed when missing: the volume buttons write to them.
sed "s|@VOICE_SERVER@|$SERVER|" deploy/cube/config.json > "$TMP/config.json"
ssh cube '[ -f /data/sunday/config.json ]' < /dev/null || put "$TMP/config.json" /data/sunday/config.json 644
put deploy/cube/S99sunday /etc/init.d/S99sunday 755
put deploy/cube/adckey_function.sh /etc/adckey/adckey_function.sh 755
put deploy/cube/cube-color.sh /data/cube-color.sh 755
ssh cube 'sh -s' < deploy/cube/retire-factory.sh
ssh cube "sh -s swap $NEXT $(($(wc -l < "$TMP/files")))" < deploy/cube/swap-agent.sh \
  || { echo "the new agent is not running on the cube" >&2; exit 1; }
