# ops

Pi jobs that keep Sunday live and healthy. The running copies are in `~/bin` on the Pi, run by cron:

- `voice-autodeploy.sh` (every 5 minutes): when `main` here or tether's `main` moves, it runs the replay checks and `deploy/deploy-server.sh` from `~/voice-src/Sunday`, then copies any changed `car/` file into `~/sunday-car` and restarts `sunday-car`.
- `sunday-device-check.py` (every 15 minutes): checks and repairs Sunday on the Pi, Windows, the Mac and the cube, and keeps the Windows app on `develop`. Status is one file, `~/sunday-device-check/report.md`, updated in place. It sends no email.

`car/` runs on the Pi from `~/sunday-car` as the `sunday-car` service, deployed from `main` by `voice-autodeploy.sh`.
