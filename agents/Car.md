# The car gateway

`car/CarGateway.py` serves Sunday to the iPhone from anywhere, the truck (a Ram 1500) included.
Tailscale Funnel carries `https://sunday.tail1f78d7.ts.net/car` to it on 127.0.0.1:8795, so the
phone reaches it on cellular with no VPN. Every route but `/car/health` needs the voice server's
phone key in `X-Sunday-Key`.

- `car/services/trucks/TruckService.py`: one truck command or status read through Uconnect
  (py-uconnect); prints one JSON line.
- `car/services/briefings/BriefingService.py`: the spoken drive briefing, built with no model.
- `car/CarRoutine.py`: the morning and evening truck routine, on the Pi's clock.
- `car/services/feeds/HomeFeedService.py`: the app's live picture, sent as it changes.
- `car/utils/cars/CarUtility.py`: shared paths, JSON files, the log, clock times, running `TruckService.py`.

## Questions

    GET /car/phone?text=...                 the answer as one WAV
    GET /car/phone/stream?sid=<n>&text=...  the first sentence's WAV, its words in X-Sunday-Said
    GET /car/phone/next?sid=<n>             each later piece's WAV, then the text "done"

- A truck command ("start the truck", "lock the truck", "is the truck locked", "how much gas")
  runs `TruckService.py` with no model. The exchange is noted in Sunday's conversation through the
  voice server's `/phone/note`.
- Anything else goes to the voice server's `/phone` (or `/phone/text` for the streaming routes).
  The gateway voices the words through the voice server's localhost-only `/speak`.
- Shortcuts can't play audio while it downloads, so the streaming shortcut fetches the answer a
  piece at a time. Each piece is voiced at 24 kHz as soon as its words are in, so the first
  sentence plays without waiting on the rest.

## The truck

    GET /car/status    the widgets' JSON

- `TruckService.py` reads its login from CryptoFort (`uconnect-email`, `uconnect-password`,
  `uconnect-pin`) through `~/bin/with-credential.py` and runs under `venv/`.
- Uconnect's remote-status snapshot can stay stale for days, and this truck supports no live
  refresh. So a status read also weighs confirmed remote commands (Sunday's, kept in
  `state/truck-events.json`, and the official app's, from Uconnect's notifications) and the
  briefing's CarPlay arm and Driving Focus play times.
- A remote start counts as running for its 15-minute cycle. A briefing play in the last five
  minutes means the truck is being driven. Range and tires count as current only while their
  report is under two hours old and the truck hasn't been driven since. Every answer names its
  source and time.
- `/car/status` answers from files only and never wakes the truck: the last status read
  (`state/truck-status.json`), the last command, the last briefing's words and the last answer's
  words (`state/last-answer.json`).

## Briefing

    GET /car/briefing/arm      CarPlay connected: arm it and prepare the words (no sound)
    GET /car/briefing          the WAV, only while the arm is fresh (20 minutes); ?force=1 skips the checks
    GET /car/briefing/text     {"ok", "said", "skipped"}

- CarPlay often connects while the driver is still walking up after a remote start, so it only
  arms the briefing. Driving Focus, set to turn on when the iPhone detects driving, plays it. A
  passenger ride gets nothing, since there was no arm.
- The words: the weather in Springfield, today's remaining calendar events, any pipeline follow-up due
  or overdue, a new email from a lead or a partner, and the truck only when a tire is low or range
  is under about 50 miles. At most once per 30 minutes.
- `tools/services/shortcuts/PhoneShortcutService.py --arm` and `--briefing` build the two
  shortcuts. The steps a script can't do, on the phone:
  1. Shortcuts, Automation: when CarPlay connects, run Sunday Briefing Arm.
  2. When Driving Focus turns on, run Sunday Briefing. Turn Ask Before Running and Notify When Run off for both.
  3. Settings, Focus, Driving, While Driving: Automatically (motion), not CarPlay or Bluetooth.

## Truck routine

`CarRoutine.py` starts the truck, then unlocks it once the truck confirms it's running:

    25 6 * * 1-5   python3 ~/sunday-car/CarRoutine.py run morning
    55 16 * * *    python3 ~/sunday-car/CarRoutine.py run evening

- **Morning**, weekdays at 6:25. Skipped on New Year's Day, Memorial Day, the Fourth of July,
  Labor Day, Thanksgiving and the Friday after, Christmas Eve and Christmas (a weekend one is
  observed on a weekday), and unless Ram's service last saw the truck within 400 m of home.
- **Evening**, every day at 4:55 PM. Only when Ram's service last saw the truck at work, or, when
  it can't say, the phone is at work.
- Home and work are in `state/places.json`, on the Pi only. A failing Ram service is retried for
  about two minutes. Each slot runs once a day.
- A run on the Pi's clock sends what it did to the phone as a follow-up (a skip only shows in the
  list). The app's Run Truck Routine action asks the same way, with where the phone is:

      GET /car/routine?slot=morning|evening&wait=20[&test=1]   headers X-Sunday-Lat, X-Sunday-Lon
      GET /car/routine/result?id=<run>&wait=20

- `test=1` makes every check and sends nothing to the truck. Runs are kept in `state/routine.json`.

## What the app draws from

    GET /car/home/stream    the live picture, as server-sent events
    GET /car/followups?after=<n>&wait=<s>, /car/followups/audio?n=<n>, /car/followups/claim?n=<n>
    GET /car/routines       every routine on the Pi, for the widgets

- The live picture is `data.home`: `state` (`live`, `busy` or `calm`), `waiting` (how many
  conversations are waiting on the owner, from the same list the popups get), `working`,
  `finished` and `attention` (failed jobs, sites down, low tires, an event soon, mail).
- It comes from the voice server's `/events` and `/jobs`, the uptime monitor, the truck's last
  status, and the Mac's calendar and mail. Routines come from the voice server's `/routines`, and
  follow-ups from `data/followups.json`.

## On the Pi

    ~/sunday-car/              car/, plus venv/ (pip install -r requirements.txt) and state/
    deploy/sunday-car.service  runs CarGateway.py; deploy/deploy-car.sh copies changed files and restarts it
    sudo tailscale funnel --bg --set-path /car http://127.0.0.1:8795
    deploy/ntfy/setup.sh       the phone's push server: ntfy on 127.0.0.1:2586, Funnel :8443, data/ntfy.json

- `services/pushes/PushService.py` pushes a follow-up the app hasn't claimed in 4 s, with its
  state in `state/followup-pushes.json`. `ops/sunday-device-check.py` times each push to the
  phone's read in ntfy's log and raises one not read within 2 minutes.

    ./services/trucks/TruckService.py status                    one live read of the truck
    python3 CarRoutine.py plan morning 29.79 -94.91 --when "2026-11-26 06:25"   a decision, offline

Log: `~/sunday-car/car-gateway.log`.
