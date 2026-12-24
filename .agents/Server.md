# The voice server

`server/VoiceServer.py` listens on port 8794. Know which service decides what before changing one.
It starts everything and takes the connections; the work is in `server/services/`:

- `CubeSessionService.py`: one device's connection and what its parts share. Each part is an object on it:
  the wake (`wakes/`), the open mic and its pauses (`listens/`), the open ear (`open_ears/`), a turn
  (`turns/`), its speaker (`outputs/`) and talking over it (`barge_ins/`).
- `HTTPRouteService.py`: every HTTP route. `AskService.py`: a question's whole answer, as text.
- `PhoneAnswerService.py`: a question from the phone. `VoiceSessionService.py`: the Claude Code sessions that answer.
- `muted` and `job_runner` are replaced while running: read them as `MuteService.muted` and
  `VoiceJobService.job_runner`, never with `from ... import`.

## The pipeline, in order

- **Hearing.** Silero VAD finds speech. `TurnEndService.py` decides the speaker has finished: the
  transcript reads finished and Smart Turn v3 hears a sentence's end, or 1.8 s of silence passes.
  Parakeet TDT 0.6B (int8, sherpa-onnx) transcribes it. `SpeakerIDService.py` scores the voice
  against the owner's TitaNet-small voiceprint. `NonspeechService.py` drops coughs and clicks.
- **Answering.** `InstantAnswerService.py` answers from code what has one right answer (the time, a
  sum, a unit, the weather at home, a timer). `LivePictureService.py` keeps what's true now in
  `data/live.json` (weather, the truck's last status from the gateway's files, the Garmin
  watch, sites down, the Mac's push), so most "what's" questions need no lookup. `ClaudeCLIService.py` starts model
  processes ahead of time. `FastAnswerService.py`'s quick voice answers settled knowledge while the
  full agent starts. `SplitService.py` answers a request that is really several separate things as
  parts side by side. Claude Code on the Pi answers the rest, with the recent conversation from
  `memory.sqlite3` (`HistoryUtility.py`).
- **Jobs.** Real work (a fix, research, a change to a site) never runs inside a spoken turn.
  `JobService.py` starts a job, the turn says what started, and the job's result is said when it
  lands. Jobs run on the Pi or on the Mac, side by side, and are kept in `data/jobs.sqlite3`; work
  cut off by a restart is picked back up. A job works in a clone and releases its change, never in
  the running copies.
- **Before anything is spoken.** `SpeechGateService.py` checks every answer against Sunday's
  speaking rules (code first, a Haiku judge for the rest). `BrevityUtility.py` holds a reply to four
  English sentences. `RepeatGuardService.py` stops anything being said twice. `SpokenFormUtility.py`
  and `PronunciationUtility.py` rewrite a line the way a person says it. Nothing is ever shown: an
  answer too big for a voice is its gist and an offer to go on, and `sayable()`
  (`SpokenReplyUtility.py`) cuts any canvas block or fenced code a model still writes.
- **Acting.** `ActionGateService.py` is a PreToolUse hook on Sunday's own sessions. A send, a
  payment or a deletion runs without a spoken yes only when the owner's words started it (the
  voiceprint's verdict, or a question from the owner's phone or keyboard) and a separate model,
  given the owner's preferences and the exact command, says it makes sense. It fails closed. Every
  decision lands in `data/decisions.jsonl` (`ActionGateService.py why`).
- **Talking over it.** Sunday ducks instead of stopping, and `BargeInService.py` sorts what was said
  into stop, redirect or continue.

## Dictation

What someone dictates in a chat is written down here and is never a question. Both addresses answer
this machine only, with the phone key; the car gateway is their caller (Phone.md).

- `ws /dictate`: one binary message of 16 kHz mono s16le, at most 15 s, answered `{"text"}` or
  `{"error"}`. It is a websocket because `websockets` reads no request body. The same recognizer
  reads it, one clip at a time, and a decode can't be interrupted, so a question asked meanwhile waits
  for the clip. The log gets its length and time; the sound and the words are neither logged nor kept.
- `GET /dictating?s=20`: holds the wake word for that many seconds, 30 at most, and `s=0` lets go.
  The hold is one number in memory (`dictating_until`), so a device that dies while dictating lets go by
  itself. There is one for everybody: when two people dictate, the first to stop frees it until the
  other's next renewal.
- During a hold, saying "Sunday" to the cube or any ear does nothing, for anyone in the house: the device
  is told to stand down, with no chime or ring. No follow-up window opens, always listening opens nothing,
  talking over Sunday is ignored by the server (the cube's own "stop" still works), and the open ears'
  sound is kept as silence. A listen always listening had opened, and a follow-up window nobody has spoken
  in, close when the hold starts. A button press always listens, and a question already being asked goes on.
- A wake the cube held while it was disconnected doesn't say what started it, so during a hold it stands down.

## Around the pipeline

- `TalkModeService.py`: the conversation windows and who holds the conversation (`local`, `grok`
  or `elevenlabs`; `/talk/<mode>`, kept in `data/talk_mode.json`). Also always-listening
  (`/always/on`, `/always/off`, `data/always_listen.json`): one device at a time keeps its mic open
  while quiet (the one talked to or used last, else a home cube while the owner is home) and
  answers only what was said to Sunday.
- **What the popups draw from**, on the `/events` websocket, beside the turn itself (`listening`,
  `status`, `speaking`, `spoken`, `done`, ...): `level` (how loud the speaker is, only in a listen
  that has been shown), `envelope` (how loud each 50 ms of Sunday's own speech is, and when it
  starts playing), `turn` (the follow-up window has opened or closed), and on
  `listening`, `named` (its name was said) and `cut` (Sunday was talking and got cut off).
- `FollowUpService.py`: late answers for the iPhone.
- `ChatService.py`: every Claude Code session on the Pi, the Mac and the PC.
- `RoutineService.py`: every routine on the Pi.
- `TranscriptService.py`: indexes Claude Code transcripts (`transcripts-sync.timer`, every five minutes).
- `GarminService.py`: the owner's Garmin watch, read through Garmin's Personal API. The live picture takes
  today's figures from it every ten minutes; its `days`, `sleep` and `workouts` answer for past ones. The key is
  `garmin-gcdc-api-key` in the credential store. It lasts a year at most, and Garmin emails a week before it ends.
- `FactService.py`: maps each kind of information to where it lives.
- `WaitLineService.py`: what Sunday says while something takes longer. The phone's wait line is written for the
  moment by the quick model (the question's tone, the device, the hour, how long it has been), checked so it
  never claims a result, a time or another worker, never reads the request back, and never repeats a recent
  opening; a house wait line is the running tool's true fact with a fitting lead-in. "Stop saying that"
  bans the last line's opening (`data/wait_lines.json`, capped). An answer that lands before its wait line
  plays is played instead of it, and nothing goes out late; one that is nearly in holds the line back a
  moment first to see whether it makes it (`WAIT_SWAP_GRACE_S`). One that lands while the line is playing
  is held until the line is over before it goes out (`wait_line_left`), since the app says an answer to a
  phone question out loud as soon as it has it. How long a line is heard for is worked out in one place,
  `WaitLineService.speaking_s`, by the hold and by the audit that checks it.
- **One question, one answer.** The same words heard on the phone and on a house speaker within twelve
  seconds are answered once, out loud in the house; the phone's copy stops or never starts and the phone
  stays quiet (`twin_claim`, `twin_of`).
- `SpeechAuditService.py`: reads the speech log hourly for repeats, stale answers and answers said over
  the wait line still covering them.
- `MemoryService.py`: folds quiet sessions into long-term notes.
- `OutboxService.py`: keeps each device's recent sentences so a dropped link resumes where it left off.
- `ClaudeCLIService.py`, `FileUtility.py`, `TextUtility.py`, `CommandUtility.py`,
  `EnvironmentUtility.py` and `ServerConstants.py`: the helpers the rest share.

## Voices and personality

- Kokoro by default (`deploy/voice.conf`), a Piper voice if set there, or ElevenLabs
  (`ElevenTTSService.py`; `/voice/elevenlabs`, `/voice/local`, or by voice).
- The ElevenLabs key comes from the credential store at start (`deploy/voice-start.sh`).
- The personality is `server/constants/prompts/system_prompt.txt`.

## Configuration

- **The profile** holds every machine name: `~/.config/owner/owner.json`, or the
  file `OWNER_CONFIG` names. Read a key with
  `python3 server/constants/profiles/OwnerConfig.py get <key>`. It sets `host.ssh`, `host.user`,
  `host.home`, `host.lan_ip`, `host.voice_port`, `desk.ssh` (the Mac mini), `macbook.ssh`, `pc.ssh`, `voice.home_ssid`,
  `voice.home_gateways` and the rest.
- **Beside the profile**, never in the repo: `devices.json` and `presence.json` (Devices.md), `prompts/<name>` (added to the chat prompt
  of the same name in `popup/constants/prompts/`), and `voice-fixtures/` (the recordings and conversations the replay
  runs on; without them it fails). The profile's `home` is the town for the weather, `calendars` and `partners` feed
  the truck briefing, and `cube.lan_ip` is where the device check looks for the cube.
- **Secrets** stay in the credential store and reach one process's environment through
  `~/bin/with-credential.py`: the ElevenLabs key, the Uconnect login, the Garmin key, the routine mail key. Claude
  Code runs on the Pi's own login (`~/.claude/config/machine.env`, the service's environment file).
- **The phone key** is made by the voice server on its first start (`data/phone_key`). `/phone`,
  the car gateway and the popups all use it.
- **Voice settings** are environment variables in `deploy/voice.conf`. The rest of the server's
  knobs are in `server/constants/voices/VoiceConfig.py`.

| Variable | What it does |
| --- | --- |
| `VOICE_HOST` | the host `deploy/deploy-server.sh` deploys to (default `host.ssh`) |
| `VOICE_TTS`, `VOICE_TTS_SPEAKER` | the local voice model and speaker (`deploy/voice.conf`) |
| `SUNDAY_EAR_SERVER`, `SUNDAY_EAR_DEVICE` | `MicEarService.py`'s server (default from the profile) and name (default `mic`) |
| `SUNDAY_EAR_INPUT`, `SUNDAY_EAR_OUTPUT` | `MicEarService.py`'s mic and speaker, by number or name |
| `SUNDAY_EAR_DUPLEX=1` | `MicEarService.py` keeps listening while it talks, for a speakerphone that cancels its own echo |
