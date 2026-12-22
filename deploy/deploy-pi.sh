#!/bin/sh
# Runs by hand on the Pi from the repo top, to set up a new machine: installs the missing packages in
# deploy/pi/packages.txt and the settings files in deploy/pi/. Changes nothing that already matches.
set -e
missing=$(for p in $(cat deploy/pi/packages.txt); do
  dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'ok installed' || echo "$p"
done)
[ -z "$missing" ] || sudo apt-get install -y $missing
changed=
for f in $(cd deploy/pi && find etc opt -type f); do
  sudo cmp -s "deploy/pi/$f" "/$f" && continue
  sudo install -D -m644 "deploy/pi/$f" "/$f"
  echo "installed /$f"
  changed=1
done
[ -z "$changed" ] && echo "settings already match" || echo "restart the Pi to load the new settings"
