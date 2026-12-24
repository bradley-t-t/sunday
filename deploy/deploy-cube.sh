#!/bin/sh
# Install the Sunday agent on the cube and make it the only application there.
set -e
cd "$(dirname "$0")/.."
ssh cube 'mkdir -p /data/sunday/lib /data/sunday/wake'
# The start-up file goes last: one restarted before the modules it imports are there would not start.
for f in $(git ls-files 'cube/*/*.py' | sed 's|^cube/||'); do
  cat "cube/$f" | ssh cube "mkdir -p /data/sunday/$(dirname "$f") && cat > /data/sunday/$f"
done
cat cube/SundayCube.py | ssh cube 'cat > /data/sunday/SundayCube.py'
# The settings are only installed when missing: the volume buttons write to them. The
# server is the host's LAN address and voice port from the owner's profile.
HOST=$(python3 server/constants/profiles/OwnerConfig.py get host.lan_ip "$(python3 server/constants/profiles/OwnerConfig.py get host.lan_name localhost)")
PORT=$(python3 server/constants/profiles/OwnerConfig.py get host.voice_port 8794)
[ -n "$HOST" ] && [ -n "$PORT" ] || { echo "no server address for the cube: check host.lan_ip and host.voice_port in the profile" >&2; exit 1; }
SERVER="ws://$HOST:$PORT"
sed "s|@VOICE_SERVER@|$SERVER|" deploy/cube/config.json | ssh cube '[ -f /data/sunday/config.json ] || cat > /data/sunday/config.json'
for f in cube/constants/wakes/* popup/constants/wake-words/*; do cat $f | ssh cube "cat > /data/sunday/wake/$(basename $f)"; done
for f in cube/lib/*; do cat $f | ssh cube "cat > /data/sunday/lib/$(basename $f)"; done
cat deploy/cube/S99sunday | ssh cube 'cat > /etc/init.d/S99sunday; chmod 755 /etc/init.d/S99sunday'
cat deploy/cube/adckey_function.sh | ssh cube 'cat > /etc/adckey/adckey_function.sh; chmod 755 /etc/adckey/adckey_function.sh'
cat deploy/cube/cube-color.sh | ssh cube 'cat > /data/cube-color.sh; chmod 755 /data/cube-color.sh'
ssh cube 'sh -s' < deploy/cube/retire-factory.sh
# Old copies of the audio code and agent, under names no longer used, go before the restart.
ssh cube 'rm -f /data/sunday/cube_audio.py /data/sunday/sunday_cube.py'
ssh cube 'rm -rf /data/sunday/services/injections'
ssh cube '/etc/init.d/S99sunday restart; sync; sleep 6; tail -5 /tmp/sunday.log
ps w | grep -q "[S]undayCube.py"' || { echo "the agent is not running on the cube" >&2; exit 1; }
