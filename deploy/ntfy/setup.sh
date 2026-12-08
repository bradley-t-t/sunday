#!/bin/bash
# Sets up Sunday's push server on the Pi, idempotently: ntfy from its own apt repository, this
# folder's server.yml, Funnel on :8443, one secret topic anyone may read and only the Pi may
# write. What the Pi needs to publish goes to ~/voice-assistant/data/ntfy.json (never the repo).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$HOME/voice-assistant/data/ntfy.json
if ! command -v ntfy >/dev/null; then
  sudo mkdir -p /etc/apt/keyrings
  sudo curl -fsSL -o /etc/apt/keyrings/ntfy.gpg https://archive.ntfy.sh/apt/keyring.gpg
  echo "deb [arch=arm64 signed-by=/etc/apt/keyrings/ntfy.gpg] https://archive.ntfy.sh/apt stable main" |
    sudo tee /etc/apt/sources.list.d/ntfy.list >/dev/null
  sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ntfy
fi
sudo install -m 644 "$HERE/server.yml" /etc/ntfy/server.yml
sudo mkdir -p /var/cache/ntfy /var/lib/ntfy && sudo chown ntfy:ntfy /var/cache/ntfy /var/lib/ntfy
sudo systemctl enable -q ntfy && sudo systemctl restart ntfy
sudo tailscale funnel --bg --https=8443 http://127.0.0.1:2586 >/dev/null
if [ ! -s "$OUT" ]; then
  topic="sunday-$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 28)"
  sudo ntfy user list 2>&1 | grep -q 'user sunday-pi' ||
    NTFY_PASSWORD="p$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')" sudo -E ntfy user add sunday-pi >/dev/null
  sudo ntfy access sunday-pi "$topic" write-only >/dev/null
  sudo ntfy access everyone "$topic" read-only >/dev/null
  token=$(sudo ntfy token add sunday-pi 2>&1 | grep -o 'tk_[A-Za-z0-9]*')
  umask 077
  printf '{"url": "http://127.0.0.1:2586", "public": "https://sunday.tail1f78d7.ts.net:8443", "topic": "%s", "token": "%s"}\n' \
    "$topic" "$token" > "$OUT"
fi
echo "ntfy $(dpkg-query -W -f='${Version}' ntfy) up; topic in $OUT"
