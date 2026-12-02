#!/bin/sh
# Start the voice server with the ElevenLabs key from the credential store in its environment
# only. Without the key it speaks in Kokoro's voice until the next start, so the vault is tried
# four times over about two minutes before it starts without.
APP="$HOME/voice-assistant"
CRED="$HOME/bin/with-credential.py"
for try in 1 2 3 4; do
  if timeout 30 "$CRED" elevenlabs-api-key=ELEVENLABS_API_KEY -- true 2>/dev/null; then
    exec "$CRED" elevenlabs-api-key=ELEVENLABS_API_KEY -- "$APP/venv/bin/python" -u "$APP/voice_server.py"
  fi
  [ "$try" = 4 ] || sleep 10
done
echo "$(date '+%F %T') vault unreachable; starting without ElevenLabs" >&2
exec "$APP/venv/bin/python" -u "$APP/voice_server.py"
