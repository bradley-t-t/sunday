#!/bin/sh
# Without the ElevenLabs key the server uses Kokoro's voice until the next start, so the vault
# is tried four times over about two minutes first.
APP="$HOME/voice-assistant"
CRED="$HOME/bin/with-credential.py"
for try in 1 2 3 4; do
  if timeout 30 "$CRED" elevenlabs-api-key=ELEVENLABS_API_KEY -- true; then
    exec "$CRED" elevenlabs-api-key=ELEVENLABS_API_KEY -- "$APP/venv/bin/python" -u "$APP/VoiceServer.py"
  fi
  [ "$try" = 4 ] || sleep 10
done
echo "$(date '+%F %T') vault unreachable; starting without ElevenLabs" >&2
exec "$APP/venv/bin/python" -u "$APP/VoiceServer.py"
