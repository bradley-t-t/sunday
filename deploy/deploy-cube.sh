#!/bin/sh
# Install the Sunday agent on the cube and make it the only application there.
# `deploy-cube.sh behind` changes nothing: it prints each file the cube doesn't hold as this checkout does.
set -e
cd "$(dirname "$0")/.."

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
if [ "${1:-}" = behind ]; then
  # The code in use is beside the file SundayCube.py links to; the library and wake words are read from /data/sunday.
  sed -E 's# (lib|wake)/# /data/sunday/\1/#' "$TMP/sources" > "$TMP/want"
  { echo "deploy/cube/S99sunday /etc/init.d/S99sunday"
    echo "deploy/cube/adckey_function.sh /etc/adckey/adckey_function.sh"
    echo "deploy/cube/cube-color.sh /data/cube-color.sh"; } >> "$TMP/want"
  cut -d' ' -f2 "$TMP/want" | ssh cube 'cd "$(dirname "$(readlink -f /data/sunday/SundayCube.py)")" && { xargs sha256sum 2>/dev/null; echo read; }' > "$TMP/have"
  grep -qx read "$TMP/have" || { echo "the cube's files could not be read" >&2; exit 1; }
  while read -r from to; do
    grep -qxF "$(shasum -a 256 < "$from" | cut -d' ' -f1)  $to" "$TMP/have" || echo "$from"
  done < "$TMP/want"
  exit 0
fi
while read -r from to; do echo "$(size "$from") $to"; done < "$TMP/sources" > "$TMP/files"
KB=$(awk '{ kb += int($1 / 1024) + 4 } END { print kb }' "$TMP/files")
NEXT=$(ssh cube "sh -s prepare $KB" < deploy/cube/swap-agent.sh)
[ -n "$NEXT" ] || { echo "the cube named no folder for the new agent" >&2; exit 1; }
while read -r from to; do
  ssh cube "mkdir -p /data/sunday/$NEXT/$(dirname "$to") && cat > /data/sunday/$NEXT/$to" < "$from"
done < "$TMP/sources"
ssh cube "cat > /data/sunday/$NEXT/files" < "$TMP/files"
# The settings are only installed when missing: the volume buttons write to them.
if ! ssh cube '[ -f /data/sunday/config.json ]' < /dev/null; then
  # The server is the host's LAN address and voice port from the owner's profile.
  HOST=$(python3 server/constants/profiles/OwnerConfig.py get host.lan_ip "$(python3 server/constants/profiles/OwnerConfig.py get host.lan_name)")
  PORT=$(python3 server/constants/profiles/OwnerConfig.py get host.voice_port 8794)
  [ -n "$HOST" ] && [ -n "$PORT" ] || { echo "no server address for the cube: check host.lan_ip and host.voice_port in the profile" >&2; exit 1; }
  sed "s|@VOICE_SERVER@|ws://$HOST:$PORT|" deploy/cube/config.json > "$TMP/config.json"
  put "$TMP/config.json" /data/sunday/config.json 644
fi
put deploy/cube/S99sunday /etc/init.d/S99sunday 755
put deploy/cube/adckey_function.sh /etc/adckey/adckey_function.sh 755
put deploy/cube/cube-color.sh /data/cube-color.sh 755
ssh cube 'sh -s' < deploy/cube/retire-factory.sh
ssh cube "sh -s swap $NEXT $(($(wc -l < "$TMP/files")))" < deploy/cube/swap-agent.sh \
  || { echo "the new agent is not running on the cube" >&2; exit 1; }
