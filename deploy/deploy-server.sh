#!/bin/sh
# Push the voice server to the host and restart it. The host is VOICE_HOST, or host.ssh in the
# owner's profile; the units are rendered for host.user and host.home there. Every check before the
# restart leaves the running server alone when it fails.
set -e
cd "$(dirname "$0")/.."
profile() { python3 server/mtoa_config.py get "$@"; }
# Nothing is copied until the replay passes here (server/selftest_replay.py). ops/voice-autodeploy.sh
# runs this file with the next line edited to the replay's --offline form.
python3 server/selftest_replay.py || { echo "the replay failed, so nothing was deployed" >&2; exit 1; }
HOST=${VOICE_HOST:-$(profile host.ssh)}
[ -n "$HOST" ] || { echo "no host: set host.ssh in the profile or VOICE_HOST" >&2; exit 1; }
RUSER=$(profile host.user "$(ssh "$HOST" 'id -un')")
[ -n "$RUSER" ] || { echo "no remote user: set host.user in the profile, or check that $HOST answers" >&2; exit 1; }
RHOME=$(profile host.home "$(ssh "$HOST" 'printf %s "$HOME"')")
[ -n "$RHOME" ] || { echo "no remote home: set host.home in the profile, or check that $HOST answers" >&2; exit 1; }
UNITS=$(mktemp -d)
trap 'rm -rf "$UNITS"' EXIT
for unit in voice-assistant.service transcripts-sync.service transcripts-sync.timer voice.conf; do
  sed -e "s|@USER@|$RUSER|g" -e "s|@HOME@|$RHOME|g" "deploy/$unit" > "$UNITS/$unit"
done
ssh "$HOST" 'mkdir -p ~/voice-assistant/data ~/voice-assistant/models'
SERVER="server/voice_server.py server/eleven_tts.py server/memory.py server/outbox.py server/claude_cli.py server/util.py server/transcripts.py server/relay.py server/action_gate.py server/facts.py server/history.py server/selftest_replay.py server/speech_gate.py server/canvas.py server/brevity.py server/repeat_guard.py server/barge.py server/nonspeech.py server/speaker_id.py server/pronounce.py server/spoken.py server/mtoa_config.py server/speech_audit.py server/selftest_audit.py server/selftest_other_mic.py server/selftest_fakes.py server/selftest_mac_wake.py server/selftest_one_answers.py server/selftest_phone.py server/fast.py server/split.py server/instant.py server/live.py server/jobs.py server/turn_end.py server/selftest_latency.py server/selftest_concurrency.py server/selftest_spoken.py server/followups.py server/talk.py server/chats.py server/rhythm.py server/routines.py server/voice_config.py server/voice_models.py server/cube_registry.py server/whose_voice.py server/speech_out.py server/job_hook.py server/job_words.py server/job_session.py server/jobs_cli.py server/jobs_check.py server/instant_words.py server/instant_math.py server/instant_weather.py server/instant_cases.py server/live_check.py server/chats_scan.py server/system_prompt.md server/action_gate_prompt.md server/barge_judge_prompt.md server/barge_unaddressed_prompt.md server/directed_idle_prompt.md server/directed_prompt.md server/facts_map_prompt.md server/job_judge_prompt.md server/memory_fold_prompt.md server/quick_check_prompt.md server/quick_voice_prompt.md server/repeat_judge_prompt.md server/routine_chat_prompt.md server/speech_gate_prompt.md server/split_prompt.md server/talk_prompt.md server/requirements.txt"
rsync -a deploy/voice-start.sh $SERVER server/fixtures "$HOST":voice-assistant/
# What this deploy copied: facts.py compares it with the latest commit, the autodeploy checks it for drift.
for f in $SERVER; do basename "$f"; done | ssh "$HOST" 'cat > ~/voice-assistant/data/deployed.txt'
ssh "$HOST" "chmod +x ~/voice-assistant/voice-start.sh ~/voice-assistant/relay.py ~/voice-assistant/action_gate.py ~/voice-assistant/transcripts.py ~/voice-assistant/facts.py ~/voice-assistant/voice_server.py ~/voice-assistant/jobs.py ~/voice-assistant/live.py ~/voice-assistant/instant.py ~/voice-assistant/turn_end.py"
# The desk the relay hands work to, and the database the probes read.
ssh "$HOST" 'cd ~/voice-assistant && ./relay.py doctor && ./facts.py mailbox >/dev/null' \
  || { echo "the desk or the database can't be reached from the host, so the server was not restarted" >&2; exit 1; }
ssh "$HOST" 'fail() { echo "$1" >&2; exit 1; }
cd ~/voice-assistant && { [ -d venv ] || python3 -m venv venv; } && venv/bin/pip -q install -r requirements.txt \
  || fail "the python packages could not be installed"
cd models || fail "no models folder"
R=https://github.com/k2-fsa/sherpa-onnx/releases/download
[ -e silero_vad.onnx ] || { curl -sfL -o silero_vad.onnx.part $R/asr-models/silero_vad.onnx && mv silero_vad.onnx.part silero_vad.onnx; } \
  || fail "silero_vad could not be downloaded"
for m in asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 tts-models/vits-piper-en_US-hfc_female-medium tts-models/kokoro-multi-lang-v1_0; do
  n=$(basename $m)
  [ -d "$n" ] || { rm -rf "$n.part" && mkdir "$n.part" && curl -sfL $R/$m.tar.bz2 | tar xj -C "$n.part" && mv "$n.part/$n" "$n" && rm -rf "$n.part"; } \
    || fail "$n could not be downloaded"
done
# The speaker check (speaker_id.py): NeMo TitaNet-small. The release tag is misspelled upstream.
S=speaker/nemo_en_titanet_small.onnx
mkdir -p speaker && { [ -e $S ] || { curl -sfL -o $S.part $R/speaker-recongition-models/nemo_en_titanet_small.onnx && mv $S.part $S; }; } \
  || fail "the speaker model could not be downloaded"
# The end-of-turn model (turn_end.py): Smart Turn v3, pinned by hash.
cd .. && venv/bin/python turn_end.py fetch models || fail "the end-of-turn model could not be fetched"' \
  || { echo "the setup on the host failed, so the server was not restarted" >&2; exit 1; }
# One selftest on the host, with a data folder of its own: its file's name, and what to say when it fails.
host_selftest() {
  ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && VOICE_DATA=$d venv/bin/python selftest_'"$1"'.py; r=$?; rm -rf "$d"; exit $r' \
    || { echo "$2" >&2; exit 1; }
}
# Real Mac wakes replayed on the models here: only a wake that heard its name is answered.
host_selftest mac_wake "the Mac wake replay failed on the host, so the server was not restarted"
# One question, one answer: the standdown rules between a cube and a Mac ear, both ways round.
host_selftest one_answers "the one-answer check failed on the host, so the server was not restarted"
# The phone's /phone path: an answer in time, a late one, and what the popups show of both.
host_selftest phone "the phone check failed on the host, so the server was not restarted"
# The fast path's own selftests: fast.py, split.py, instant.py, live.py, jobs.py and turn_end.py.
ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && export VOICE_DATA=$d && for m in fast split instant live jobs; do venv/bin/python $m.py selftest >/dev/null || { echo "$m.py selftest failed" >&2; rm -rf "$d"; exit 1; }; done && venv/bin/python turn_end.py selftest models >/dev/null; r=$?; rm -rf "$d"; exit $r' \
  || { echo "the fast path checks failed on the host, so the server was not restarted" >&2; exit 1; }
# The action check that stands in for a spoken yes before a send, a payment or a deletion.
ssh "$HOST" 'cd ~/voice-assistant && python3 action_gate.py selftest' \
  || { echo "the action check failed on the host, so the server was not restarted" >&2; exit 1; }
scp -q "$UNITS/voice-assistant.service" "$UNITS/voice.conf" "$UNITS/transcripts-sync.service" "$UNITS/transcripts-sync.timer" "$HOST":/tmp/
ssh "$HOST" 'sudo install -m644 /tmp/voice-assistant.service /tmp/transcripts-sync.service /tmp/transcripts-sync.timer /etc/systemd/system/ && sudo install -D -m644 /tmp/voice.conf /etc/systemd/system/voice-assistant.service.d/voice.conf && sudo systemctl daemon-reload && sudo systemctl enable -q voice-assistant && sudo systemctl enable -q --now transcripts-sync.timer && sudo systemctl restart voice-assistant'
# The models take about half a minute to load.
ssh "$HOST" 'up=; for i in $(seq 1 45); do curl -sf -m 3 -o /dev/null localhost:8794/health && { up=1; break; }; sleep 2; done
curl -s localhost:8794/health; echo; tail -4 ~/voice-assistant/voice.log
[ -n "$up" ]' \
  || { echo "the server did not come up after the restart" >&2; exit 1; }
# /phone refuses a question without the phone key.
ssh "$HOST" 'test "$(curl -s -o /dev/null -w %{http_code} "localhost:8794/phone?text=hello")" = 403' \
  || { echo "the phone endpoint did not refuse a question without its key" >&2; exit 1; }
# The running server end to end: a replayed question answered live (selftest_replay.py --live).
ssh "$HOST" 'cd ~/voice-assistant && python3 selftest_replay.py --offline --live' \
  || { echo "the deployed server failed the live replay" >&2; exit 1; }
# The hourly speech audit, installed in cron once.
scp -q ops/speech-audit-run.sh "$HOST":bin/speech-audit-run.sh
ssh "$HOST" 'chmod +x ~/bin/speech-audit-run.sh; crontab -l | grep -q speech-audit-run || { crontab -l; echo "17 * * * *    flock -n $HOME/routine-logs/speech-audit.lock $HOME/bin/speech-audit-run.sh"; } | crontab -'
