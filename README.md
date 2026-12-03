<img src="popup/build/logo.svg" width="120" alt="Sunday" />

# Sunday

A home voice assistant. Say "Sunday" to a ThirdReality speaker cube, the Mac, or the iPhone, ask
something, and Claude answers out loud. The brain runs on a Raspberry Pi at home: speech
recognition and the default voice are local models there, and Claude Code on the Pi does the
thinking. No Home Assistant and no cloud speech service.

It is built for one house: a cube, a Pi, a Mac, a Windows PC and an iPhone. Everything Sunday draws
is black, white and Liquid Glass (see `design/`).

## Parts

| Directory | What it is | Where it runs |
| --- | --- | --- |
| `server/` | the voice server and everything an answer goes through | the Pi, `~/voice-assistant` |
| `cube/` | the cube's agent: wake word, echo cancelling, audio in and out | the cube, `/data/sunday` |
| `popup/` | the desktop app: one glass popup from Sunday's mark in the Mac's menu bar and the Windows notification area; `popup/services/ears/` is the Mac's wake word | the Mac and the PC |
| `clients/ios/` | the iPhone app, its widgets and Control Center control | the iPhone |
| `clients/MacLive.py` | the Mac's minute push of calendar, mail and presence to the Pi | the Mac (LaunchAgent) |
| `clients/desktop/services/ears/MicEarService.py` | any other computer's mic and speaker as one more ear | anywhere |
| `car/` | the car gateway: the iPhone's way in from anywhere, the truck, the drive briefing, the truck routine | the Pi, `~/sunday-car` |
| `ops/` | the cron jobs that keep Sunday deployed and healthy | the Pi, `~/bin` |
| `deploy/` | deploy scripts, systemd units and the voice settings | run from a checkout |
| `design/` | the design system: principles, tokens, components | reference |
| `tools/` | the iPhone shortcut builder and a stand-in cube for testing | the Mac |

## How the parts talk

```
cube ─────────── websocket :8794 ──────────┐
Mac popup + ear ─ SSH tunnel (18794) ──────┤
Windows popup ── tailnet ──────────────────┼──> voice server (Pi :8794) ──SSH──> Mac, PC
other ears ───── websocket :8794 ──────────┘          ▲  (chats, desk relay, Mac jobs)
                                                      │ HTTP on 127.0.0.1
iPhone app, shortcuts ── HTTPS, Tailscale Funnel /car ──> car gateway (Pi 127.0.0.1:8795) ──> TruckService.py ──> Uconnect
Mac LaunchAgent (MacLive.py) ── SSH push ──> ~/voice-assistant/data/live-mac.json
```

- **Cube and ears.** One websocket each to the voice server. The device sends 16 kHz mono s16le
  PCM as binary frames and small JSON messages (`hello`, `wake`, `ear`, `playing`, `stopped`,
  ...); the server sends speech back as 48 kHz PCM between JSON messages (`speak_start`,
  `sentence`, `sentence_end`, `speak_end`, `stop_audio`, `duck`, `listen`, ...). The cube and the
  Mac hear the same "Sunday", so one stands down. The cube wins unless he typed on or pointed at
  the Mac in the last minute: an ear's wake waits 400 ms (`VOICE_EAR_WAIT`) for the cube to report
  the same word, and when he's at the Mac a cube wake waits for the Mac's instead. An ear away from
  home skips the wait. Home or away is the Mac's reading of the network every 15 seconds, by the
  home router's hardware address (`voice.home_gateways`) seen in DHCPv6, router advertisements or
  ARP. Announcements and late answers go to the device he used last, and to a cube only at home.
- **Popups.** The Mac app reaches the voice server and the car gateway through one SSH tunnel to
  the Pi; the Windows app over the tailnet. Both subscribe to the server's `/events` websocket, and
  both read the phone key from the Pi over SSH and keep it in memory only.
- **iPhone.** The app and the shortcuts talk only to the car gateway at
  `https://sunday.tail1f78d7.ts.net/car`, with the phone key in `X-Sunday-Key`. The gateway runs
  truck commands itself and passes everything else to the voice server's localhost routes
  (`/phone`, `/phone/text`, `/speak`, `/jobs`, `/routines`, ...). See `car/README.md`.
- **The Mac and the PC.** The server reaches them over SSH (`desk.ssh` and `pc.ssh` in the profile)
  to list their Claude Code sessions (`ChatService.py`), hand work to the standing desk chat
  (`RelayService.py`), and run jobs on the Mac.

## The voice server

`server/VoiceServer.py` listens on port 8794. In order, an utterance goes through:

- **Hearing.** Silero VAD finds speech, `TurnEndService.py` decides he has finished (the transcript
  reads finished and Smart Turn v3 hears a sentence's end, or 1.8 s of silence), and Parakeet TDT
  0.6B (int8, sherpa-onnx) transcribes it. `SpeakerIDService.py` scores the voice against his TitaNet-small
  voiceprint and `NonspeechService.py` drops coughs and clicks.
- **Answering.** `InstantAnswerService.py` answers from code what has one right answer (the time, a sum, a
  unit, the weather at home, a timer). `LivePictureService.py` keeps what's true now in `data/live.json` (weather,
  the truck's last status from the gateway's files, sites down, the Mac's push), so most "what's"
  questions need no lookup. Model processes are started ahead of time (`ClaudeCLIService.py`), and
  `FastAnswerService.py`'s quick voice answers settled knowledge while the full agent starts; `SplitService.py` answers a request that is really several
  separate things as parts side by side. Claude Code on the Pi answers the rest, with the recent
  conversation from `memory.sqlite3` (`HistoryService.py`).
- **Jobs.** Real work (a fix, research, a change to a site) never runs inside a spoken turn:
  `JobService.py` starts a job, the turn says what started, and the job's result is said when it lands.
  Jobs run on the Pi or on the Mac, side by side, and are kept in `data/jobs.sqlite3`; work cut off
  by a restart is picked back up. A job works in a clone and releases its change, never in the
  running copies.
- **Before anything is spoken.** `SpeechGateService.py` checks every answer against Sunday's speaking
  rules (code first, a Haiku judge for the rest), `BrevityUtility.py` holds a reply to four English
  sentences, `RepeatGuardService.py` stops anything being said twice, `SpokenFormUtility.py` and `PronunciationService.py`
  rewrite a line the way a person says it. `CanvasService.py` puts the detail of an answer on screen
  instead of saying it.
- **Acting.** `ActionGateService.py` is a PreToolUse hook on Sunday's own sessions. A send, a payment or
  a deletion runs without a spoken yes only when his words started it (the voiceprint's verdict, or
  a question from his phone or keyboard) and a separate model, given his preferences and the exact
  command, says it makes sense. It fails closed, and every decision lands in `data/decisions.jsonl`
  (`ActionGateService.py why`).
- **Talking over it.** Sunday ducks instead of stopping, and `BargeInService.py` sorts what he said into
  stop, redirect or continue.

Around that: `TalkModeService.py` holds the conversation windows and who holds the conversation (`local`,
`grok` or `elevenlabs`; `/talk/<mode>`, kept in `data/talk_mode.json`), and always-listening
(`/always/on`, `/always/off`, `data/always_listen.json`): one device at a time keeps its mic open while quiet, the one he talked to or used last, else a home cube while he's home, and answers only what was said to Sunday. `FollowUpService.py` keeps late answers for the
iPhone. `ChatService.py` lists every Claude Code session on the Pi, the Mac and the PC; `RoutineService.py`
every routine on the Pi and in Claude; `RhythmService.py` what Sunday looks into on its own between
exchanges; `TranscriptService.py` indexes Claude Code transcripts (`transcripts-sync.timer`, every five
minutes); `FactService.py` maps each kind of information to where it lives; `SpeechAuditService.py` reads the
speech log hourly for repeats; `MemoryService.py` folds quiet sessions into long-term notes; `OutboxService.py`
keeps each device's recent sentences so a dropped link resumes where it left off; `ClaudeCLIService.py`
and the utility files (`FileUtility.py`, `TextUtility.py`, `CommandUtility.py`,
`EnvironmentUtility.py`) with `ServerConstants.py` are the helpers the rest share.

Voices: Kokoro by default (`deploy/voice.conf`), a Piper voice if set there, or ElevenLabs
(`ElevenTTSService.py`; `/voice/elevenlabs`, `/voice/local`, or by voice), whose key comes from the credential store at
start (`deploy/voice-start.sh`). The personality is `server/constants/prompts/system_prompt.md`.

## The iPhone

`clients/ios` is a personal SwiftUI app, not on the App Store. It keeps the mic open for "Sunday"
and has four tabs: Home (the live feed from `car/services/feeds/HomeFeedService.py`), Chat, Truck and Routines. A typed
question is answered as a chat reply and never said aloud; a spoken one is answered aloud. Anything
that took longer than its question could wait comes back as a follow-up (`/car/followups`). Its
README has the build steps.

Without the app, a Vocal Shortcut that hears "Sunday" runs the Sunday shortcut, built by
`tools/services/shortcuts/PhoneShortcutService.py`: it dictates the question, asks `/phone` (at home) or the car gateway,
and plays the answer. An answer that takes longer than 15 seconds (`PHONE_ANSWER_S`) is one
sentence saying it will follow, and then a follow-up in the app. `--briefing` and `--arm` build the
drive briefing's two shortcuts (see `car/README.md`).

## Deploying and updating

Sunday has one long-lived branch, `main`. Work goes on a short branch cut from `origin/main` and
lands as one squash pull request into `main`; that merge is the release. There is no `develop`, no
release pull request and no version bump. Land work the way `SHIP.md` says (on the Pi,
`/home/sunday/ship/SHIP.md`); `.github/workflows/ci.yml` runs the shared check on every pull request.

Every piece is live minutes after it lands: within a minute on the Pi and the iPhone, and within
three on the Mac and the PC. So every piece is risky and gets its review before it lands.

- **The Pi.** `ops/voice-autodeploy.sh` checks every minute. When `main` moves it runs
  `deploy/deploy-server.sh` on the Pi if `server/` or `deploy/` moved, runs `deploy/deploy-car.sh`
  to copy changed `car/` files into `~/sunday-car` at the same paths and restarts `sunday-car`, and refreshes the `ops/` jobs in `~/bin`. A file
  changed on the Pi outside a release is kept as a diff in `~/voice-assistant/data/drift/` first.
- **`deploy/deploy-server.sh`** copies nothing until `server/__tests__/VoiceServer.test.py replay` passes, then copies
  the `server/` folder tree as it is into `~/voice-assistant` (old flat files left there are cleared), checks the desk and the database are reachable, installs Python packages and
  models, and runs the Mac wake replay, the one-answer check, the phone check, the fast path
  tests and the action check on the Pi before it restarts the server. After the restart it
  checks `/phone` refuses a request without the key and runs a live replay.
- **The iPhone.** When `clients/ios` moves on `main`, the autodeploy has the Mac build `main` and
  install it on the phone (`clients/ios/scripts/mac-install-main.sh`).
- **The Mac and Windows apps** follow `main`: `ops/sunday-device-check.py`, every three minutes,
  keeps both running and connected, has the Mac build, sign and install its own app, and patches the
  Windows app's `app.asar` with the changed files.
- **The cube** is deployed by hand: `deploy/deploy-cube.sh` copies the agent, its library and its
  init script, installs `config.json` only when missing (the volume buttons write to it), retires
  the factory software (`deploy/cube/retire-factory.sh`) and restarts it.
- **Design.** `ops/design-upkeep-run.sh` makes one design improvement a day and lands it on
  `main` through a pull request and its check.

## Configuration

- **The profile** holds every machine name: `~/.claude/profile/mtoa.json`,
  `~/.config/mtoa/mtoa.json`, or the file `MTOA_CONFIG` names (`server/constants/profiles/MTOAConfig.py get <key>`).
  It sets `host.ssh`, `host.user`, `host.home`, `host.lan_ip`, `host.voice_port`, `desk.ssh`,
  `pc.ssh`, `voice.home_ssid`, `voice.home_gateways` and the rest.
- **Secrets** stay in the credential store and reach one process's environment through
  `~/bin/with-credential.py`: the ElevenLabs key, the Uconnect login, the routine mail key. Claude
  Code runs on the Pi's own login (`~/.claude/machine.env`, the service's environment file).
- **The phone key** is made by the voice server on its first start (`data/phone_key`). `/phone`,
  the car gateway and the popups all use it.
- **Voice settings** are environment variables in `deploy/voice.conf`; the rest of the server's
  knobs are in `server/constants/voices/VoiceConfig.py`.

| Variable | What it does |
| --- | --- |
| `VOICE_HOST` | the host `deploy-server.sh` deploys to (default `host.ssh`) |
| `VOICE_TTS`, `VOICE_TTS_SPEAKER` | the local voice model and speaker (`deploy/voice.conf`) |
| `SUNDAY_EAR_SERVER`, `SUNDAY_EAR_DEVICE` | `MicEarService.py`'s server (default from the profile) and name (default `mic`) |
| `SUNDAY_EAR_INPUT`, `SUNDAY_EAR_OUTPUT` | `MicEarService.py`'s mic and speaker, by number or name |
| `SUNDAY_EAR_DUPLEX=1` | `MicEarService.py` keeps listening while it talks, for a speakerphone that cancels its own echo |

## Running each piece

```sh
deploy/deploy-server.sh                        # deploy the voice server to the Pi and restart it
deploy/deploy-cube.sh                          # deploy the cube's agent and restart it
tools/ask "What's the weather like on Mars?"   # ask the voice server as a stand-in cube, from the Mac
cd popup && npm run dist:mac                   # build the Mac app (npm run dist:win for Windows)
python3 clients/MacLive.py install            # install the Mac's live push
```

The Mac build is signed with the Mac's Apple Development certificate (`popup/services/builds/MacSignService.js`),
so macOS keeps its microphone and system audio permissions across updates; with no certificate the
build fails. `popup/services/builds/IconService.py` redraws the icons and the logo.

Another computer as an ear:

```sh
pip install numpy sounddevice websockets pymicro-wakeword
SUNDAY_EAR_DEVICE=kitchen python3 clients/desktop/services/ears/MicEarService.py
```

On the cube, never read `/dev/mtd0` or `/dev/mtd1`: a raw read of the bootloader locks the flash
controller until a power cycle.

## Checks

```sh
python3 server/__tests__/VoiceServer.test.py replay --offline
```

Most server modules have their own test in a `__tests__` folder beside them
(`python3 server/utils/spoken_forms/__tests__/SpokenFormUtility.test.py`);
the deploy runs the ones listed above on the Pi.

Built with Python, sherpa-onnx, Kokoro and Piper on the Pi, Electron for the desktop app, and
SwiftUI for the iPhone app.
