# ops

The Pi jobs that keep Sunday deployed and healthy. Each runs from a copy in `~/bin` on the Pi, fired
by cron under `flock`.

| Job | When | What it does |
| --- | --- | --- |
| `voice-autodeploy.sh` | every minute | When `main` moves: runs `deploy/deploy-server.sh` from `~/voice-src/Sunday` if `server/` or `deploy/` moved (gated on the code checks of the conversation replay, `server/__tests__/voice_server.test.py replay --offline`; the model-judged replay runs afterwards and only reports), runs `deploy/deploy-car.sh`, which copies changed `car/` files into `~/sunday-car` at the same paths and restarts `sunday-car`, and refreshes its own, the work pickup's, the device check's and the speech audit's copies in `~/bin`. When `clients/ios` moved, the Mac builds `main` and installs it on the iPhone (`clients/ios/scripts/mac-install-main.sh`), tried every run until it goes through. Before overwriting, any running file that differs from the last release is kept as a diff in `~/voice-assistant/data/drift/<time>/`. Log: `~/routine-logs/voice-autodeploy.log`. |
| `work-pickup.py` | every 2 minutes | Asks the voice server (`/jobs/sweep`) to pick back up jobs a restart or crash cut off, start what's due, and resend answers that never reached him. Releases saved work: when `develop` holds changes `main` doesn't, has been still for two minutes and no release is open, it opens and merges a pull request from `develop` into `main` (one left open fifteen minutes is merged too). Status: `~/routine-logs/work-pickup.status.json`. |
| `sunday-device-check.py` | every 3 minutes | Checks and repairs Sunday on the Pi, Windows, the Mac and the cube, and keeps the Windows and Mac apps on `develop` (the Mac builds and signs its own with its Apple Development certificate). Report: `~/sunday-device-check/report.md`, updated in place. |
| `speech-audit-run.sh` | hourly | Checks the speech log for repeats and stale answers with `server/services/speech_audits/SpeechAuditService.py`, and reports only when something needs attention. First installed, with its cron line, by `deploy/deploy-server.sh`. Status: `~/routine-logs/speech-audit.status.json`. |
| `design-upkeep-run.sh` | daily at 4:30 | One design improvement to `design/`, `popup/` and `clients/ios/`, made by a Claude turn following `design-upkeep.prompt.md` in its own clone (`~/work/sunday-design`), then landed on `develop` through a pull request. Installs itself from `develop` each run. Status: `~/routine-logs/design-upkeep.status.json`. |

`car/` runs on the Pi from `~/sunday-car` as the `sunday-car` service, deployed from `main` by
`voice-autodeploy.sh`.
