# Deploying and updating

## Landing

- `main` is the only long-lived branch. Work goes on a short branch cut from `origin/main` and
  lands as one squash pull request into `main`; that merge is the release. Never create `develop`,
  a release pull request or a version bump.
- Land work the way SHIP.md says (`/home/sunday/ship/SHIP.md` on the Pi).
  `.github/workflows/ci.yml` runs the shared check on every pull request. It builds the chat window
  again and fails when `popup/views/chats` differs from what was committed.
- `main` is live within a minute on the Pi and the iPhone, and within three on the Macs and the PC.

## What deploys what

- **The Pi.** `ops/voice-autodeploy.sh` checks every minute. When `main` moves it runs
  `deploy/deploy-server.sh` if `server/` or `deploy/` moved, runs
  `deploy/deploy-phone.sh`, and refreshes the `ops/` jobs in `~/bin`. A file changed on the Pi
  outside a release is kept as a diff in `~/voice-assistant/data/drift/` first.
- **`deploy/deploy-server.sh`** copies nothing until `server/__tests__/VoiceServer.test.py replay`
  passes. Before it touches the host it waits up to `VOICE_LOAD_WAIT` seconds (600) for the host's
  one-minute load average to fall to `VOICE_LOAD_MAX` (a quarter over one job a core), because the
  host checks replay audio through the models on those cores; a host that never quietens makes it
  exit 75 with nothing copied, which the autodeploy reads as a release still to try. Then it copies the `server/` tree as it is into `~/voice-assistant`
  (old flat files there are cleared), checks the desk and the database are
  reachable, installs Python packages and models, and runs the Mac wake replay, the one-answer
  check, the phone check, the fast path tests and the action check on the Pi before it restarts
  the server. After the restart it checks `/phone` refuses a request without the key and runs a
  live replay.
- **`deploy/deploy-phone.sh`** copies changed `phone/` files into `~/sunday-phone` at the same paths, and
  the chat engine from `popup/` (its services, `utils/chats`, `constants/chats` and prompts), and restarts `sunday-phone` when `phone/` code changed.
- **`deploy/deploy-devices.sh`** copies changed `devices/` files into `~/sunday-devices`, installs
  `devices/requirements.txt` into its venv when that file changes, and installs and restarts the
  `sunday-devices` service. The autodeploy runs it beside the car's.
- **`deploy/deploy-site.sh`** copies `site/` into `~/live-agent`, installs the `live-agent` service and
  restarts it when either changed. When the new copy doesn't answer, it puts the last one back.
- **The iPhone.** When `clients/ios` or the Reactor it bundles moves on `main`, the autodeploy has the Mac mini build `main` and
  install it on the phone (`clients/ios/scripts/mac-install-main.sh`), or the MacBook when the Mac mini finds no phone.
- **The Mac's live push.** When `clients/MacLive.py`, `clients/mac` or `popup/services/presences/MacPresenceService.py`
  moves on `main`, the autodeploy copies all three to `~/.sunday/live` on the Mac mini (`trenton-mini`), where
  the calendar and mail are read, and on the Mac, and runs `MacLive.py install` on the Mac, so the LaunchAgent `com.sunday.live` runs `main`'s copy and never the Mac's own checkout. An
  asleep Mac is tried again every ten minutes; a Mac that refuses the copy puts the run on attention.
- **The Mac and Windows apps** follow `main`: `ops/sunday-device-check.py` keeps both running and
  connected, has the MacBook and the Mac mini each build and install their own app (signed on the Mac mini when the
  MacBook has no usable certificate, since Apple revokes one Mac's when another asks for its own), and patches the Windows app's
  `app.asar` with the changed files and `Sunday.exe` with a changed icon. Neither builds the chat
  window; they ship its committed files. The first install on the Mac mini turns `ear` and `meter` off in the
  app's settings: nobody is there to answer their permission prompts, and the server knows one listening Mac.
- **The cube** follows `main`: `ops/sunday-device-check.py` has the Mac mini, which holds the cube's key, compare the
  cube's files with `main` (`deploy/deploy-cube.sh behind`) when they move there and once a day, and run
  `deploy/deploy-cube.sh` when any differ, once the cube has been quiet for a minute with its microphones on. A
  failed update is reported and not tried again until the next day or the next change. `deploy/deploy-cube.sh` sends the agent, its library and its wake words to
  whichever of `/data/sunday/agent-1` and `agent-2` is not running, replaces its init script, installs
  `config.json` only when missing (the volume buttons write to it) and retires the factory software
  (`deploy/cube/retire-factory.sh`). `deploy/cube/swap-agent.sh` then points the link `/data/sunday/SundayCube.py`
  at the new folder, restarts it, and puts the old agent back unless the new one reaches the voice server
  within a minute, so deploy only while the voice server is up.

## The Pi jobs

Each runs on the Pi from a copy in `~/bin`, fired by cron under `flock`. The device check's modules
(`ops/services/device_checks`) are copied to `~/bin/services/device_checks` with it.

| Job | When | What it does | Log or status |
| --- | --- | --- | --- |
| `voice-autodeploy.sh` | every minute | Deploys what moved on `main` (above). The deploy gates on the replay's code checks (`replay --offline`); the model-judged replay runs after and only reports. Refreshes every `ops/` job's copy in `~/bin`. Retries the iPhone install every run until it goes through. | `~/routine-logs/voice-autodeploy.log` |
| `work-pickup.py` | every 2 minutes | Asks the voice server (`/jobs/sweep`) to resume jobs a restart cut off, start what's due, and resend answers that never arrived. Releases nothing. | `~/routine-logs/work-pickup.status.json` |
| `sunday-device-check.py` | every 3 minutes | Checks and repairs Sunday on the Pi, Windows, both Macs and the cube, and keeps the Windows and Mac apps and the cube on `main`. | `~/sunday-device-check/report.md` |
| `speech-audit-run.sh` | hourly | Checks the speech log for repeats and stale answers with `server/services/audits/SpeechAuditService.py`; reports only when something needs attention. First installed, with its cron line, by `deploy/deploy-server.sh`. | `~/routine-logs/speech-audit.status.json` |
| `supabase-mcp-refresh.py` | when Job Watch finds the sign-in expired | Renews Claude Code's Supabase sign-in. | none |
| `design-upkeep-run.sh` | daily at 4:30 | At most one fault in the Reactor fixed in its own clone (`~/work/sunday-design`), made by a Claude turn following `tools/constants/designs/DesignUpkeepPrompt.txt`, landed on `main` once all 182 changes between circumstances measure smooth, a separate judge passes it and its check is green. Installs itself from `main` each run. | `~/routine-logs/design-upkeep.status.json` |

`phone/` runs on the Pi from `~/sunday-phone` as the `sunday-phone` service, and `devices/` from
`~/sunday-devices` as the `sunday-devices` service (port 8796, tailnet only).

## Running each piece

```sh
deploy/deploy-server.sh                          # deploy the voice server to the Pi and restart it
deploy/deploy-cube.sh                            # deploy the cube's agent and restart it
tools/Ask.sh "What's the weather like on Mars?"  # ask the voice server as a stand-in cube, from the Mac
cd popup && npm ci --ignore-scripts && npm run build:pages  # build the chat and devices windows' pages, then commit popup/views
cd popup && npm run dist:mac                     # build the Mac app (npm run dist:win for Windows)
python3 clients/MacLive.py install               # install the Mac's live push (the autodeploy does this from ~/.sunday/live)
```

- The Mac build is signed with the Mac's Apple Development certificate
  (`popup/services/builds/MacSignService.js`), so macOS keeps its microphone and system audio
  permissions across updates. With no certificate the build fails.
- `popup/services/builds/IconService.py` redraws the icons.
- Pin the chat window's libraries to exact versions: the check compares the built files byte for byte.
  Delete a font from `popup/views/chats/fonts` by hand when nothing uses it, since the build clears nothing.

Another computer as an ear:

```sh
pip install numpy sounddevice websockets pymicro-wakeword
SUNDAY_EAR_DEVICE=kitchen python3 clients/desktop/services/ears/MicEarService.py
```
