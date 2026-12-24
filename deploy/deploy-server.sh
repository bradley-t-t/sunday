#!/bin/sh
# The host is VOICE_HOST, else host.ssh in the profile. If any check before the restart fails,
# the running server is left alone; DEPLOY_COPIED and DEPLOY_RESTARTED mark which of those two
# points this run reached, so a caller can say what the host and the running server hold.
set -e
cd "$(dirname "$0")/.."
profile() { python3 server/constants/profiles/OwnerConfig.py get "$@"; }
# Nothing is copied until the replay passes here (server/__tests__/VoiceServer.test.py replay).
# ops/voice-autodeploy.sh runs this file with the next line edited to the replay's --offline form.
python3 server/__tests__/VoiceServer.test.py replay || { echo "the replay failed, so nothing was deployed" >&2; exit 1; }
HOST=${VOICE_HOST:-$(profile host.ssh)}
[ -n "$HOST" ] || { echo "no host: set host.ssh in the profile or VOICE_HOST" >&2; exit 1; }
RUSER=$(profile host.user "$(ssh "$HOST" 'id -un')")
[ -n "$RUSER" ] || { echo "no remote user: set host.user in the profile, or check that $HOST answers" >&2; exit 1; }
RHOME=$(profile host.home "$(ssh "$HOST" 'printf %s "$HOME"')")
[ -n "$RHOME" ] || { echo "no remote home: set host.home in the profile, or check that $HOST answers" >&2; exit 1; }
# The host checks below replay real audio through the models on the host's own cores, so a host
# already busy loses races inside them and fails a release whose code is fine - and then fails
# putting the last one back, on the same cores, for the same reason. Wait here, before anything on
# the host is touched, for the host's one-minute load to come down to about one job a core. When
# it never does, exit 75 with nothing copied and nothing restarted: the caller reads 75 as a
# release still to try rather than a release that failed.
LOAD_WAIT=${VOICE_LOAD_WAIT:-600}      # seconds to wait out a busy host before giving the slot up
if [ "$LOAD_WAIT" -gt 0 ]; then
  LOAD=$(ssh "$HOST" sh -s "$LOAD_WAIT" "${VOICE_LOAD_MAX:-0}" <<'LOADWAIT'
w=$1; m=$2
c=$(nproc 2>/dev/null) || c=1
[ "$m" != 0 ] || m=$(awk -v c="$c" 'BEGIN{print c*1.25}')
n=$((w / 5)); [ "$n" -gt 0 ] || n=1
for _ in $(seq 1 "$n"); do
  l=$(cut -d" " -f1 /proc/loadavg)
  awk -v l="$l" -v m="$m" 'BEGIN{exit !(l<=m)}' && { echo "ready $l $m $c"; exit 0; }
  sleep 5
done
echo "busy $(cut -d" " -f1 /proc/loadavg) $m $c"
LOADWAIT
  ) || { echo "the host's load could not be read, so nothing was deployed" >&2; exit 1; }
  echo "host load before the checks: $LOAD" >&2
  set -- $LOAD
  [ "$1" != busy ] || { echo "the host is too busy for the deploy's checks: a one-minute load of $2 on $4 cores, over the $3 they need, for the whole $LOAD_WAIT seconds this waited. Nothing was copied and the server was not touched" >&2; exit 75; }
fi
UNITS=$(mktemp -d)
trap 'rm -rf "$UNITS"' EXIT
for unit in voice-assistant.service transcripts-sync.service transcripts-sync.timer voice.conf; do
  sed -e "s|@USER@|$RUSER|g" -e "s|@HOME@|$RHOME|g" "deploy/$unit" > "$UNITS/$unit"
done
ssh "$HOST" 'mkdir -p ~/voice-assistant/data ~/voice-assistant/models'
# From here on the host's files change. DEPLOY_COPIED names a file made at this point, so
# ops/voice-autodeploy.sh knows a failure below needs the last good release put back.
[ -z "${DEPLOY_COPIED:-}" ] || : > "$DEPLOY_COPIED"
# No --delete: data/, models/, venv/ and voice.log live only on the host and must survive.
rsync -a --exclude __pycache__ --exclude '*.pyc' deploy/voice-start.sh "$HOST":voice-assistant/
# New files first: a hook or job command that starts mid-copy never loads a changed file before the new one it imports.
rsync -a --ignore-existing --exclude __pycache__ --exclude '*.pyc' server/ "$HOST":voice-assistant/
rsync -a --exclude __pycache__ --exclude '*.pyc' server/ "$HOST":voice-assistant/
# What this deploy copied, as paths under server/: FactService.py compares it with the latest commit,
# the autodeploy checks it for drift, and the old-layout cleanup below keeps only these.
git ls-files server | sed 's|^server/||' | ssh "$HOST" 'cat > ~/voice-assistant/data/deployed.txt'
ssh "$HOST" "cd ~/voice-assistant && chmod +x voice-start.sh VoiceServer.py services/relays/RelayService.py services/actions/ActionGateService.py services/transcripts/TranscriptService.py services/facts/FactService.py services/jobs/JobService.py services/pictures/LivePictureService.py services/answers/InstantAnswerService.py services/utterances/TurnEndService.py"
# The desk the relay hands work to.
ssh "$HOST" 'cd ~/voice-assistant && ./services/relays/RelayService.py doctor' \
  || { echo "the desk can't be reached from the host, so the server was not restarted" >&2; exit 1; }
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
# The speaker check: NeMo TitaNet-small. The release tag is misspelled upstream.
S=speaker/nemo_en_titanet_small.onnx
mkdir -p speaker && { [ -e $S ] || { curl -sfL -o $S.part $R/speaker-recongition-models/nemo_en_titanet_small.onnx && mv $S.part $S; }; } \
  || fail "the speaker model could not be downloaded"
# The end-of-turn model (services/utterances/TurnEndService.py): Smart Turn v3, pinned by hash.
cd .. && venv/bin/python services/utterances/TurnEndService.py fetch models || fail "the end-of-turn model could not be fetched"' \
  || { echo "the setup on the host failed, so the server was not restarted" >&2; exit 1; }
# One part of __tests__/VoiceServer.test.py on the host, with a data folder of its own: its name, and what to say when it fails.
host_selftest_run() {
  ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && VOICE_DATA=$d venv/bin/python __tests__/VoiceServer.test.py '"$1"'; r=$?; rm -rf "$d"; exit $r'
}
# A part that fails is run once more before the deploy is called off: these replay real audio through the
# models on the four cores the rest of Sunday also uses, and a case that lost that race comes back right on its own.
host_selftest() {
  host_selftest_run "$1" && return
  echo "the $1 part failed on the host; running it once more before the deploy is called off" >&2
  # A release that is really broken fails both runs, so nothing here is let through. One lost race with
  # no rerun failed a release on the same code and then failed putting the last one back.
  host_selftest_run "$1" || { echo "$2" >&2; exit 1; }
}
# Real Mac wakes replayed on the models here: only a wake that heard its name is answered.
host_selftest mac-wake "the Mac wake replay failed on the host, so the server was not restarted"
# One question, one answer: the standdown rules between a cube and a Mac ear, both ways round.
host_selftest one-answer "the one-answer check failed on the host, so the server was not restarted"
# The phone's /phone path: an answer in time, a late one, and what the popups show of both.
host_selftest phone "the phone check failed on the host, so the server was not restarted"
# The fast path's own tests: fast answers, splits, instant answers, live pictures, jobs, then turn ends.
# Failing lines print under the test's name; $t is unquoted on purpose: the turn-end entry has an argument.
ssh "$HOST" 'cd ~/voice-assistant && d=$(mktemp -d) && o=$(mktemp) && export VOICE_DATA=$d && r=0
for t in services/answers/__tests__/FastAnswerService.test.py services/splits/__tests__/SplitService.test.py services/answers/__tests__/InstantAnswerService.test.py services/pictures/__tests__/LivePictureService.test.py services/jobs/__tests__/JobHookService.test.py services/jobs/__tests__/JobService.test.py "services/utterances/__tests__/TurnEndService.test.py models"; do
  venv/bin/python $t >"$o" 2>&1 && continue
  echo "$t failed" >&2
  { grep -e "^FAIL" -e "^Traceback" -e Error "$o" || tail -20 "$o"; } | tail -20 >&2
  r=1
  break
done
rm -rf "$d" "$o"; exit $r' \
  || { echo "the fast path checks failed on the host, so the server was not restarted" >&2; exit 1; }
# The action check that stands in for a spoken yes before a send, a payment or a deletion.
ssh "$HOST" 'cd ~/voice-assistant && python3 services/actions/__tests__/ActionGateService.test.py' \
  || { echo "the action check failed on the host, so the server was not restarted" >&2; exit 1; }
# The speech audit reading a log the same way every time: what it has to raise, and what it must not.
ssh "$HOST" 'cd ~/voice-assistant && python3 services/audits/__tests__/SpeechAuditService.test.py' \
  || { echo "the speech audit check failed on the host, so the server was not restarted" >&2; exit 1; }
# Removes code files this deploy didn't put there, never data/, models/, venv/, voice.log or
# voice-start.sh. A failed cleanup only warns.
ssh "$HOST" 'cd ~/voice-assistant && L=data/deployed.txt && [ -s $L ] || exit 1
for f in *.py *.md; do [ -f "$f" ] && ! grep -qxF "$f" $L && rm -f "$f"; done
find services utils constants __tests__ -type f ! -path "*/__pycache__/*" 2>/dev/null | while read -r f; do grep -qxF "$f" $L || rm -f "$f"; done
exit 0' \
  || echo "the old layout could not be cleared on the host; the deploy goes on" >&2
scp -q "$UNITS/voice-assistant.service" "$UNITS/voice.conf" "$UNITS/transcripts-sync.service" "$UNITS/transcripts-sync.timer" "$HOST":/tmp/
# From here on the running server changes. DEPLOY_RESTARTED names a file made at this point, as
# DEPLOY_COPIED is made where the host's files start changing, so ops/voice-autodeploy.sh can say
# whether a failure below left the server running the code this run copied: every check from here
# down (the health wait, the phone endpoint, the live replay) runs against the restarted server.
[ -z "${DEPLOY_RESTARTED:-}" ] || : > "$DEPLOY_RESTARTED"
ssh "$HOST" 'sudo install -m644 /tmp/voice-assistant.service /tmp/transcripts-sync.service /tmp/transcripts-sync.timer /etc/systemd/system/ && sudo install -D -m644 /tmp/voice.conf /etc/systemd/system/voice-assistant.service.d/voice.conf && sudo systemctl daemon-reload && sudo systemctl enable -q voice-assistant && sudo systemctl enable -q --now transcripts-sync.timer && sudo systemctl restart voice-assistant'
# The models take about half a minute to load.
ssh "$HOST" 'up=; for i in $(seq 1 45); do curl -sf -m 3 -o /dev/null localhost:8794/health && { up=1; break; }; sleep 2; done
curl -s localhost:8794/health; echo; tail -4 ~/voice-assistant/voice.log
[ -n "$up" ]' \
  || { echo "the server did not come up after the restart" >&2; exit 1; }
# /phone refuses a question without the phone key.
ssh "$HOST" 'test "$(curl -s -o /dev/null -w %{http_code} "localhost:8794/phone?text=hello")" = 403' \
  || { echo "the phone endpoint did not refuse a question without its key" >&2; exit 1; }
# The running server end to end: a replayed question answered live (__tests__/VoiceServer.test.py replay --live).
ssh "$HOST" 'cd ~/voice-assistant && python3 __tests__/VoiceServer.test.py replay --offline --live' \
  || { echo "the deployed server failed the live replay" >&2; exit 1; }
# The hourly speech audit, installed in cron once.
scp -q ops/speech-audit-run.sh "$HOST":bin/speech-audit-run.sh
ssh "$HOST" 'chmod +x ~/bin/speech-audit-run.sh; crontab -l | grep -q speech-audit-run || { crontab -l; echo "17 * * * *    flock -n $HOME/routine-logs/speech-audit.lock $HOME/bin/speech-audit-run.sh"; } | crontab -'
