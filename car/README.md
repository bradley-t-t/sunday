# Sunday car gateway

Sunday from the iPhone anywhere, the truck (2026 Ram 1500 Laramie) included.

The Sunday shortcut (`tools/phone_shortcut.py` in this repo), run by the Action button or by
the Vocal Shortcut that hears "Sunday", dictates the question and asks
`https://sunday.tail1f78d7.ts.net/car/phone?text=...` with the voice server's phone key in
`X-Sunday-Key`, then plays the WAV that comes back. Tailscale Funnel carries `/car` to
`car_gateway.py` on 127.0.0.1:8795, so it works on cellular with no VPN on the phone.

- Truck commands (start, stop, lock, unlock, horn, status) run `truck.py`, which uses
  [py-uconnect](https://github.com/hass-uconnect/py-uconnect) (`RAM_US`), with no model involved.
  A status read will ask the truck for a live update when it supports one (`DEEPREFRESH`
  or `VF`). This Ram does not: those are the official app's refresh commands, and `VF`
  is rejected with HTTP 403. The official app's pull-to-refresh only re-reads the same
  cached endpoints `Client.refresh()` already uses. Confirmed start, stop, lock and
  unlock also do not update that remote-status snapshot.

  When that snapshot is stale, `status` uses confirmed remote commands (ones we sent,
  and ones in Uconnect notifications, including the official app) plus the drive
  briefing's CarPlay arm and Driving Focus play times. A remote start is treated as
  running for 15 minutes unless he takes over; a briefing play in the last five
  minutes means he is driving. It always names the source and time, and never states
  running or locked as current unless the evidence still is. Range and tyres are only
  treated as current when their own report is less than two hours old and he has not
  started driving since then.
- Other questions go to the voice server's `/phone` while Claude has usage, and to Grok Bot
  through `~/bin/claude-fallback.py` while it doesn't. No xAI API key is used.

## Streaming

Shortcuts can't play audio as it downloads, so the streaming shortcut asks for the answer a
piece at a time and plays each piece as it comes:

    GET /car/phone/stream?sid=<random>&text=...   the first sentence's WAV
    GET /car/phone/next?sid=<random>              each later piece's WAV, then the text "done"

All the pieces are voiced at once as soon as the answer's words are in, so the first sentence
plays without waiting for the rest to be voiced or downloaded. They are 24 kHz, half the size
of `/phone`'s WAV. `/phone` itself is unchanged for the older shortcut. The answer's words still
arrive whole (Claude's speech gate checks the full answer, and Grok Bot hands back a whole
reply), so streaming saves the time spent voicing and downloading the rest, not the time the
model takes.

## On the Pi

    ~/sunday-car/                 car_gateway.py, truck.py, venv/ (pip install -r requirements.txt)
    CryptoFort                    uconnect-email, uconnect-password, uconnect-pin, read by truck.py
                                  through ~/bin/with-credential.py (never a file on disk)
    sudo tailscale funnel --bg --set-path /car http://127.0.0.1:8795

    python3 car_gateway.py --selftest    offline checks, including the briefing
    ./truck.py status                    one live read of the truck (Claude runs it the same way)
    python3 briefing.py --selftest       the briefing's words, with no network

## Briefing

CarPlay often connects while he is still walking up, after a remote start, so
that is not when the briefing speaks.

When CarPlay connects, the Sunday Briefing Arm shortcut (this repo,
`tools/phone_shortcut.py --arm`) asks `https://sunday.tail1f78d7.ts.net/car/briefing/arm`.
The Pi remembers that and prepares the words. No sound is played.

When Driving Focus turns on, the Sunday Briefing shortcut
(`tools/phone_shortcut.py --briefing`) asks `/car/briefing` and plays the WAV, but
only if that CarPlay arm is still fresh (20 minutes). Driving Focus must be set
to turn on automatically when iPhone detects driving (motion), not when CarPlay
or the truck's Bluetooth connects. That is when he is actually in the truck and
moving, after he has pressed Start. A passenger ride does not get a briefing,
because there was no arm.

The spoken summary is the weather in Springfield, today's remaining calendar events,
any pipeline follow-up that is due or overdue, a new email only when it is from
a lead or a partner, and the truck only when a tire is low or range is under
about 50 miles. There is no model on this path, and no xAI key. It is debounced
to once per 30 minutes.

Uconnect's status lags by minutes to hours and has no flag that distinguishes a
remote start from the driver pressing Start, so the Pi does not wait on the
truck's ignition. Shortcuts also cannot sit and poll for long without timing out.

The iPhone cannot create a Personal Automation from here. After the signed
shortcuts are in `~/Documents/Shortcuts/` on the Mac, the steps left on the phone
are:

1. Add Sunday Briefing and Sunday Briefing Arm if they are not already in Shortcuts
   (Files → the two .shortcut files).
2. If a Personal Automation already runs Sunday Briefing when CarPlay connects,
   change it to run Sunday Briefing Arm instead, with Ask Before Running and
   Notify When Run both off.
3. Shortcuts → Automation → New → When Driving Focus Turns On → Run Shortcut
   "Sunday Briefing", with Ask Before Running and Notify When Run both off.
4. Settings → Focus → Driving → While Driving → Automatically (when iPhone
   detects you might be driving). Not CarPlay, and not the truck's Bluetooth.

    GET /car/briefing/arm        prepare the words when CarPlay connects
    GET /car/briefing            the WAV, only if armed
    GET /car/briefing/text       {"ok", "said", "skipped"} for a live check
    GET /car/briefing/text?force=1   skip the arm and the debounce

## Truck routine

`routine.py` starts the truck, then unlocks it once the truck confirms it's running, at two
times, on the Pi's own clock (nothing on the phone has to fire):

    25 6 * * 1-5   python3 ~/sunday-car/routine.py run morning
    55 16 * * *    python3 ~/sunday-car/routine.py run evening

- **Morning**, weekdays at 6:25: skipped on New Year's Day, Memorial Day, the Fourth of July,
  Labor Day, Thanksgiving and the Friday after, Christmas Eve and Christmas (and the weekday one
  is observed on when it falls on a weekend), and unless Ram's service last saw the truck within
  400 m of home.
- **Evening**, every day at 4:55pm: only when Ram's service last saw the truck parked at work, or,
  when it can't say, when the phone is at work.

Home and work are in `state/places.json` on the Pi only (taken from his saved Maps places,
never sent to any map service). Ram's service failing is tried again for about two minutes.
Each slot runs once a day. `test=1` makes every check and sends nothing to the truck.

    GET /car/routine?slot=morning|evening&wait=20[&test=1]   headers X-Sunday-Lat, X-Sunday-Lon
    GET /car/routine/result?id=<run>&wait=20
    python3 routine.py plan morning 29.79 -94.91 --when "2026-11-26 06:25"   a decision, offline

Runs are in `state/routine.json` and the gateway log. A run on the Pi's clock sends what it did to
the phone as a follow-up (a skip is only in the list). The Sunday app's Run Truck Routine action
asks `/car/routine` with where the phone is, for a run by hand; a result it didn't collect goes
to the phone as a follow-up too.

    GET /car/routine/status    the two slots with when each runs next, the latest runs and the
                               next mornings skipped for a holiday, for the app's Truck screen
    python3 routine.py status  the same, on the Pi

## The app's Truck and Routines screens

    GET /car/truck?do=start|stop|lock|unlock|horn|status   runs it on the truck through truck.py
                                                           (up to a minute) and answers
                                                           {"ok", "say", "action", "status"}, status
                                                           being what /car/status says after
    GET /car/jobs                                          the voice server's background jobs
    GET /car/jobs/stop?id=<job>                            stop one
    GET /car/routines                                      every routine on the Core and in the cloud
    GET /car/routines/log?id=<id>                          the end of one Core routine's latest log
    GET /car/routines/chat?id=<id|new>[&text=][&reset=1]   a message about a routine, or about the one
                                                           being made, answered by Claude, which makes
                                                           the change once he has agreed to it; with no
                                                           text, the conversation so far
    GET /car/routines/delete?id=<id>                       take one crontab routine off the Core

The buttons ask before they start, stop, unlock or honk the truck. The jobs and the routines come
from the voice server's own `/jobs` and `/routines`, which answer only on the Pi itself, so the
gateway passes them on. A chat message goes the same way, and the gateway waits almost three minutes
on it, since Claude answers it and then makes the change.

## Status for the phone's widgets

    GET /car/status        header X-Sunday-Key: <phone key>

JSON from files already on the Pi, for the Sunday app's widgets: the last truck status read
(state/truck-status.json, written by truck.py whenever a status read succeeds), the last
command Sunday sent (state/truck-events.json), the last briefing words, the last answer's words
(state/last-answer.json), and whether Claude is out of usage. /car/phone/stream also sends
the answer's words, URL-encoded, in an X-Sunday-Said header, for the app's captions. It never runs truck.py, so it never contacts Uconnect or wakes the truck.
