#!/bin/sh
# Push the brain to sunday and restart it. Claude runs on the Pi's own Claude Code
# login (machine.env); speech recognition and the voice are local models.
set -e
cd "$(dirname "$0")/.."
ssh sunday 'mkdir -p ~/voice-assistant/data ~/voice-assistant/models'
rsync -a deploy/voice-start.sh server/voice_server.py server/transcripts.py server/relay.py server/speech_gate.py server/canvas.py server/repeat_guard.py server/barge.py server/nonspeech.py server/fixtures server/speaker_id.py server/pronounce.py server/speech_audit.py server/selftest_audit.py server/selftest_other_mic.py server/system_prompt.md server/requirements.txt sunday:voice-assistant/
ssh sunday "chmod +x ~/voice-assistant/voice-start.sh ~/voice-assistant/relay.py ~/voice-assistant/transcripts.py ~/voice-assistant/voice_server.py"
ssh sunday 'cd ~/voice-assistant && { [ -d venv ] || python3 -m venv venv; } && venv/bin/pip -q install -r requirements.txt
cd models
R=https://github.com/k2-fsa/sherpa-onnx/releases/download
[ -e silero_vad.onnx ] || curl -sfLO $R/asr-models/silero_vad.onnx
for m in asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 tts-models/vits-piper-en_US-hfc_female-medium tts-models/kokoro-multi-lang-v1_0; do
  [ -d "$(basename $m)" ] || { curl -sfL $R/$m.tar.bz2 | tar xj; }
done
# The speaker check (speaker_id.py): NeMo TitaNet-small. The release tag is spelled that way.
mkdir -p speaker && [ -e speaker/nemo_en_titanet_small.onnx ] || curl -sfL -o speaker/nemo_en_titanet_small.onnx $R/speaker-recongition-models/nemo_en_titanet_small.onnx'
scp -q deploy/voice-assistant.service deploy/voice.conf deploy/transcripts-sync.service deploy/transcripts-sync.timer sunday:/tmp/
ssh sunday 'sudo install -m644 /tmp/voice-assistant.service /tmp/transcripts-sync.service /tmp/transcripts-sync.timer /etc/systemd/system/ && sudo install -D -m644 /tmp/voice.conf /etc/systemd/system/voice-assistant.service.d/voice.conf && sudo systemctl daemon-reload && sudo systemctl enable -q voice-assistant && sudo systemctl enable -q --now transcripts-sync.timer && sudo systemctl restart voice-assistant'
sleep 8
ssh sunday 'curl -s localhost:8794/health; echo; tail -4 ~/voice-assistant/voice.log'
# The hourly speech audit: reports repeats and stale answers through the routine attention path.
scp -q deploy/speech-audit-run.sh sunday:bin/speech-audit-run.sh
ssh sunday 'chmod +x ~/bin/speech-audit-run.sh; crontab -l | grep -q speech-audit-run || { crontab -l; echo "17 * * * *    flock -n /home/sunday/routine-logs/speech-audit.lock /home/sunday/bin/speech-audit-run.sh"; } | crontab -'
