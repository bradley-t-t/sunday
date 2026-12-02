#!/bin/sh
# Push the brain to the host and restart it. Claude runs on the host's own Claude Code
# login (machine.env); speech recognition and the voice are local models. The host is
# VOICE_HOST, or host.ssh in the owner's profile; the units are rendered for the account
# the profile names there (host.user and host.home).
set -e
cd "$(dirname "$0")/.."
profile() { python3 server/mtoa_config.py get "$@"; }
# Nothing is copied until the replay of 2026-10-15 passes here: the code checks, and the
# speech gate's judge on every case three times (server/selftest_replay.py).
python3 server/selftest_replay.py || { echo "the replay failed, so nothing was deployed" >&2; exit 1; }
HOST=${VOICE_HOST:-$(profile host.ssh)}
[ -n "$HOST" ] || { echo "no host: set host.ssh in the profile or VOICE_HOST" >&2; exit 1; }
RUSER=$(profile host.user "$(ssh "$HOST" 'id -un')")
RHOME=$(profile host.home "$(ssh "$HOST" 'printf %s "$HOME"')")
UNITS=$(mktemp -d)
trap 'rm -rf "$UNITS"' EXIT
for unit in voice-assistant.service transcripts-sync.service transcripts-sync.timer voice.conf; do
  sed -e "s|@USER@|$RUSER|g" -e "s|@HOME@|$RHOME|g" "deploy/$unit" > "$UNITS/$unit"
done
ssh "$HOST" 'mkdir -p ~/voice-assistant/data ~/voice-assistant/models'
SERVER="server/voice_server.py server/transcripts.py server/relay.py server/action_gate.py server/baton_bridge.py server/facts.py server/history.py server/selftest_replay.py server/speech_gate.py server/canvas.py server/brevity.py server/repeat_guard.py server/barge.py server/nonspeech.py server/speaker_id.py server/pronounce.py server/spoken.py server/mtoa_config.py server/speech_audit.py server/selftest_audit.py server/selftest_other_mic.py server/selftest_mac_wake.py server/selftest_one_answers.py server/selftest_phone.py server/selftest_fallback.py server/selftest_baton_wait.py server/fast.py server/split.py server/instant.py server/live.py server/jobs.py server/turn_end.py server/selftest_latency.py server/selftest_concurrency.py server/selftest_spoken.py server/followups.py server/talk.py server/chats.py server/rhythm.py server/routines.py server/system_prompt.md server/requirements.txt"
# Tether is its own repo (github.com/bradley-t-t/tether), checked out beside this one; Sunday
# imports the copy this puts next to it.
TETHER=${TETHER_DIR:-../tether}
[ -f "$TETHER/tether.py" ] || { echo "no Tether checkout at $TETHER: clone bradley-t-t/tether there or set TETHER_DIR" >&2; exit 1; }
rsync -a deploy/voice-start.sh $SERVER "$TETHER/tether.py" server/fixtures "$HOST":voice-assistant/
# What this deploy copied, so `facts.py voice` compares what runs here against the latest commit.
for f in $SERVER tether.py; do basename "$f"; done | ssh "$HOST" 'cat > ~/voice-assistant/data/deployed.txt'
ssh "$HOST" "chmod +x ~/voice-assistant/voice-start.sh ~/voice-assistant/relay.py ~/voice-assistant/action_gate.py ~/voice-assistant/transcripts.py ~/voice-assistant/facts.py ~/voice-assistant/voice_server.py ~/voice-assistant/tether.py ~/voice-assistant/jobs.py ~/voice-assistant/live.py ~/voice-assistant/instant.py ~/voice-assistant/turn_end.py"
# Tether also checks the host's own Claude Code sessions and project threads: its hooks in the
# host's user settings, pointing at that copy.
ssh "$HOST" 'sh -s -- "$HOME/voice-assistant/tether.py"' < "$TETHER/install.sh"
# Voice work needs a desk to go to, and the probes a database to read: neither missing is
# found out by a question. Checked before the restart, so a failure leaves the running server alone.
ssh "$HOST" 'cd ~/voice-assistant && ./relay.py doctor && ./facts.py mailbox >/dev/null' \
  || { echo "the desk or the database can't be reached from the host, so the server was not restarted" >&2; exit 1; }
ssh "$HOST" 'cd ~/voice-assistant && { [ -d venv ] || python3 -m venv venv; } && venv/bin/pip -q install -r requirements.txt
cd models
R=https://github.com/k2-fsa/sherpa-onnx/releases/download
[ -e silero_vad.onnx ] || curl -sfLO $R/asr-models/silero_vad.onnx
for m in asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 tts-models/vits-piper-en_US-hfc_female-medium tts-models/kokoro-multi-lang-v1_0; do
  [ -d "$(basename $m)" ] || { curl -sfL $R/$m.tar.bz2 | tar xj; }
done
# The speaker check (speaker_id.py): NeMo TitaNet-small. The release tag is spelled that way.
mkdir -p speaker && [ -e speaker/nemo_en_titanet_small.onnx ] || curl -sfL -o speaker/nemo_en_titanet_small.onnx $R/speaker-recongition-models/nemo_en_titanet_small.onnx
# Whether he has finished talking, heard at a short pause (turn_end.py): Smart Turn v3, pinned by hash.
cd .. && venv/bin/python turn_end.py fetch models'
# A Mac wake word wake is answered only if its name was heard: real Mac wakes replayed through
# a Mac ear's session on the models here (server/selftest_mac_wake.py). Before the restart, so
# a failure leaves the running server alone.
ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && VOICE_DATA=$d venv/bin/python selftest_mac_wake.py; r=$?; rm -rf "$d"; exit $r' \
  || { echo "the Mac wake replay failed on the host, so the server was not restarted" >&2; exit 1; }
# One question, one answer: a Mac wake stands down while a cube is already listening to him,
# and a cube wake takes over from a Mac listen that has heard no words of his yet
# (server/selftest_one_answers.py). Before the restart, so a failure leaves the running server alone.
ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && VOICE_DATA=$d venv/bin/python selftest_one_answers.py; r=$?; rm -rf "$d"; exit $r' \
  || { echo "the one-answer check failed on the host, so the server was not restarted" >&2; exit 1; }
# The iPhone: an answer in time is played, a slow one is "Working on it" and then said in the
# house, and the popups show both (server/selftest_phone.py). Before the restart, so a failure
# leaves the running server alone.
ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && VOICE_DATA=$d venv/bin/python selftest_phone.py; r=$?; rm -rf "$d"; exit $r' \
  || { echo "the phone check failed on the host, so the server was not restarted" >&2; exit 1; }
# Claude's usage used up: a refused turn is Grok Bot's answer through claude-fallback.py, and a
# truck command never needs a model (server/selftest_fallback.py). Before the restart.
ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && VOICE_DATA=$d venv/bin/python selftest_fallback.py; r=$?; rm -rf "$d"; exit $r' \
  || { echo "the fallback check failed on the host, so the server was not restarted" >&2; exit 1; }
# The fast path, each part on its own fixtures before the restart: the quick voice, Tether's
# judge and the waiting lines (fast.py), the split judge's code half (split.py), what code answers alone (instant.py), the live picture
# (live.py), the background jobs and the hook that keeps spoken turns short (jobs.py), and the
# end-of-turn check (turn_end.py).
ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && export VOICE_DATA=$d && for m in fast split instant live jobs; do venv/bin/python $m.py selftest >/dev/null || { echo "$m.py selftest failed" >&2; rm -rf "$d"; exit 1; }; done && venv/bin/python turn_end.py selftest models >/dev/null; r=$?; rm -rf "$d"; exit $r' \
  || { echo "the fast path checks failed on the host, so the server was not restarted" >&2; exit 1; }
# Sunday acts without asking: whose words started a send, a payment or a deletion, and the
# independent check that it makes sense, decide it (server/action_gate.py). Before the restart,
# so a failure leaves the running server alone.
ssh "$HOST" 'cd ~/voice-assistant && python3 action_gate.py selftest' \
  || { echo "the action check failed on the host, so the server was not restarted" >&2; exit 1; }
# What Sunday turns down, Baton does (server/baton_bridge.py): its rules checked before the
# restart, and whether Baton has a provider here said either way. Its config and key are the
# host's own (~/.config/baton), never in this repo.
ssh "$HOST" 'cd ~/voice-assistant && python3 baton_bridge.py selftest >/dev/null' \
  || { echo "the Baton handoff rules failed on the host, so the server was not restarted" >&2; exit 1; }
# Baton has no time limit: a slow handoff is waited for, and one whose turn moved on runs to the
# end (server/selftest_baton_wait.py). Before the restart, so a failure leaves the running server alone.
ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && VOICE_DATA=$d venv/bin/python selftest_baton_wait.py; r=$?; rm -rf "$d"; exit $r' \
  || { echo "the Baton wait check failed on the host, so the server was not restarted" >&2; exit 1; }
ssh "$HOST" 'cd ~/voice-assistant && venv/bin/python baton_bridge.py doctor' \
  || echo "Baton can't take over refusals on the host yet: give it a provider and a key there" >&2
scp -q "$UNITS/voice-assistant.service" "$UNITS/voice.conf" "$UNITS/transcripts-sync.service" "$UNITS/transcripts-sync.timer" "$HOST":/tmp/
ssh "$HOST" 'sudo install -m644 /tmp/voice-assistant.service /tmp/transcripts-sync.service /tmp/transcripts-sync.timer /etc/systemd/system/ && sudo install -D -m644 /tmp/voice.conf /etc/systemd/system/voice-assistant.service.d/voice.conf && sudo systemctl daemon-reload && sudo systemctl enable -q voice-assistant && sudo systemctl enable -q --now transcripts-sync.timer && sudo systemctl restart voice-assistant'
# The models take about half a minute to load before the server answers.
ssh "$HOST" 'for i in $(seq 1 45); do curl -sf -m 3 -o /dev/null localhost:8794/health && break; sleep 2; done
curl -s localhost:8794/health; echo; tail -4 ~/voice-assistant/voice.log'
# The iPhone's shortcut asks through /phone, which answers nobody without its key.
ssh "$HOST" 'test "$(curl -s -o /dev/null -w %{http_code} "localhost:8794/phone?text=hello")" = 403' \
  || { echo "the phone endpoint did not refuse a question without its key" >&2; exit 1; }
# The running server, end to end: the 1:14 question asked as text comes back with the number
# the database holds, read live (selftest_replay.py --live).
ssh "$HOST" 'cd ~/voice-assistant && python3 selftest_replay.py --offline --live' \
  || { echo "the deployed server failed the live replay" >&2; exit 1; }
# The hourly speech audit: reports repeats and stale answers through the routine attention path.
scp -q deploy/speech-audit-run.sh "$HOST":bin/speech-audit-run.sh
ssh "$HOST" 'chmod +x ~/bin/speech-audit-run.sh; crontab -l | grep -q speech-audit-run || { crontab -l; echo "17 * * * *    flock -n $HOME/routine-logs/speech-audit.lock $HOME/bin/speech-audit-run.sh"; } | crontab -'
