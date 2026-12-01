# ops

Pi jobs that keep Sunday live and healthy. The running copies are in `~/bin` on the Pi, run by cron:

- `voice-autodeploy.sh` (every 5 minutes): when `main` here or tether's `main` moves, it runs the replay checks and `deploy/deploy-server.sh` from `~/voice-src/Sunday`, then copies any changed `car/` file into `~/sunday-car` and restarts `sunday-car`.
- `design-upkeep-run.sh` (every day at 4:30): one careful improvement to Sunday's design system (`design/`) and the apps on the Mac, Windows and the iPhone, made by a Claude turn that follows `design-upkeep.prompt.md` and checks its work in `popup/preview/`, then landed on `develop` through a pull request. It works in its own clone at `~/work/sunday-design` and installs itself again from `develop` each run. Status: `~/routine-logs/design-upkeep.status.json`, one line a run in `design-upkeep-history.log`.
- `work-pickup.py` (every 5 minutes): asks the voice server to pick back up any job a restart or a crash cut off, start any that are due, and send again any job's answer that never reached him (`jobs.py pickup`, `/jobs/sweep`). The server picks its cut-off jobs back up on every start too; this catches what goes missing between starts. Status: `~/routine-logs/work-pickup.status.json`; a run that found something adds a line to `work-pickup.log`.
- `sunday-device-check.py` (every 15 minutes): checks and repairs Sunday on the Pi, Windows, the Mac and the cube, and keeps the Windows app on `develop`. Status is one file, `~/sunday-device-check/report.md`, updated in place. It sends no email.

`car/` runs on the Pi from `~/sunday-car` as the `sunday-car` service, deployed from `main` by `voice-autodeploy.sh`.
