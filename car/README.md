# Sunday car gateway

Sunday from the iPhone anywhere, the truck (a Ram 1500) included. Tailscale Funnel carries
`https://sunday.tail1f78d7.ts.net/car` to `car_gateway.py` on 127.0.0.1:8795, so the phone reaches
it on cellular with no VPN. Every route but `/car/health` needs the voice server's phone key in
`X-Sunday-Key`.

| File | What it is |
| --- | --- |
| `car_gateway.py` | the HTTP server: the phone's questions, the truck, the briefing, the app's screens |
| `truck.py` | one truck command or status read through Uconnect ([py-uconnect](https://github.com/hass-uconnect/py-uconnect)); prints one JSON line |
| `briefing.py` | the spoken drive briefing, built with no model |
| `routine.py` | the morning and evening truck routine, on the Pi's clock |
| `home_feed.py` | the live feed behind the app's Home tab |
| `car_common.py` | helpers they share (paths, JSON files, the log, clock times, running `truck.py`) |

## Questions

    GET /car/phone?text=...                 the answer as one WAV
    GET /car/phone/stream?sid=<n>&text=...  the first sentence's WAV, its words in X-Sunday-Said
    GET /car/phone/next?sid=<n>             each later piece's WAV, then the text "done"

A truck command ("start the truck", "lock the truck", "is the truck locked", "how much gas") runs
`truck.py` with no model, and the exchange is noted in Sunday's conversation through the voice
server's `/phone/note`. Anything else goes to the voice server's `/phone` (or `/phone/text` for the
streaming routes); the gateway voices the words through the voice server's localhost-only `/speak`.

Shortcuts can't play audio as it downloads, so the streaming shortcut fetches the answer a piece at
a time. Every piece is voiced at once as soon as the words are in, at 24 kHz, so the first sentence
plays without waiting on the rest. `&chat=1` marks a question typed in the Sunday app: it is
answered as a chat reply and never voiced, and its words come back in X-Sunday-Said.

## The truck

    GET /car/truck?do=start|stop|lock|unlock|horn|status    {"ok", "say", "action", "status"}
    GET /car/status                                         the widgets' JSON

`truck.py` reads its login from CryptoFort (`uconnect-email`, `uconnect-password`, `uconnect-pin`)
through `~/bin/with-credential.py` and runs under `venv/`. Uconnect's remote-status snapshot can sit
stale for days and this truck supports no live refresh, so a status read also weighs confirmed
remote commands (Sunday's, kept in `state/truck-events.json`, and the official app's from Uconnect's
notifications) and the briefing's CarPlay arm and Driving Focus play times. A remote start counts as
running for its 15-minute cycle, a briefing play in the last five minutes means he is driving, and
range and tires are current only while their report is under two hours old and he hasn't driven
since. Every answer names its source and time.

`/car/status` answers from files only and never wakes the truck: the last status read
(`state/truck-status.json`), the last command, the last briefing's words and the last answer's words
(`state/last-answer.json`).

## Briefing

    GET /car/briefing/arm      CarPlay connected: arm it and prepare the words (no sound)
    GET /car/briefing          the WAV, only while the arm is fresh (20 minutes); ?force=1 skips the checks
    GET /car/briefing/text     {"ok", "said", "skipped"}

CarPlay often connects while he is still walking up after a remote start, so it only arms the
briefing. Driving Focus, set to turn on when the iPhone detects driving, plays it. A passenger ride
gets nothing, since there was no arm. The words: the weather in Springfield, today's remaining calendar
events, any pipeline follow-up due or overdue, a new email from a lead or a partner, and the truck
only when a tire is low or range is under about 50 miles. Once per 30 minutes at most.

`tools/phone_shortcut.py --arm` and `--briefing` build the two shortcuts. The steps a script can't
do, on the phone:

1. Shortcuts, Automation: when CarPlay connects, run Sunday Briefing Arm.
2. When Driving Focus turns on, run Sunday Briefing. Ask Before Running and Notify When Run off for both.
3. Settings, Focus, Driving, While Driving: Automatically (motion), not CarPlay or Bluetooth.

## Truck routine

`routine.py` starts the truck, then unlocks it once the truck confirms it's running:

    25 6 * * 1-5   python3 ~/sunday-car/routine.py run morning
    55 16 * * *    python3 ~/sunday-car/routine.py run evening

- **Morning**, weekdays at 6:25: skipped on New Year's Day, Memorial Day, the Fourth of July, Labor
  Day, Thanksgiving and the Friday after, Christmas Eve and Christmas (a weekend one is observed on
  a weekday), and unless Ram's service last saw the truck within 400 m of home.
- **Evening**, every day at 4:55 PM: only when Ram's service last saw the truck at work, or, when it
  can't say, the phone is at work.

Home and work are in `state/places.json` on the Pi only. A failing Ram service is tried again for
about two minutes. Each slot runs once a day. A run on the Pi's clock sends what it did to the phone
as a follow-up (a skip is only in the list). The app's Run Truck Routine action asks the same way,
with where the phone is:

    GET /car/routine?slot=morning|evening&wait=20[&test=1]   headers X-Sunday-Lat, X-Sunday-Lon
    GET /car/routine/result?id=<run>&wait=20
    GET /car/routine/status    the slots, when each runs next, the latest runs, the next holidays

`test=1` makes every check and sends nothing to the truck. Runs are kept in `state/routine.json`.

## The app's other screens

    GET /car/home, /car/home/stream     the Home feed, as JSON or server-sent events
    GET /car/followups?after=<n>&wait=<s>, /car/followups/audio?n=<n>
    GET /car/jobs, /car/jobs/stop?id=<job>
    GET /car/routines, /car/routines/log?id=, /car/routines/chat?id=<id|new>[&text=][&reset=1], /car/routines/delete?id=

The jobs, the routines and the follow-ups come from the voice server's `/jobs`, `/routines` and
`data/followups.json`; its job routes and routine changes answer only on the Pi itself, so the
gateway passes them on. A routine chat waits up to almost three minutes, since Claude answers it and then makes the
change.

## On the Pi

    ~/sunday-car/          this folder, plus venv/ (pip install -r requirements.txt) and state/
    sunday-car.service     runs car_gateway.py; ops/voice-autodeploy.sh copies changed files and restarts it
    sudo tailscale funnel --bg --set-path /car http://127.0.0.1:8795

    python3 car_gateway.py --selftest    offline checks, the briefing's included
    python3 briefing.py --selftest       the briefing's words, with no network
    python3 truck.py --selftest          the status reasoning, with no network
    ./truck.py status                    one live read of the truck
    python3 routine.py plan morning 29.79 -94.91 --when "2026-11-26 06:25"   a decision, offline

Log: `~/sunday-car/car-gateway.log`.
