# The car gateway

`phone/CarGateway.py` serves Sunday to the iPhone from anywhere, the truck (a Ram 1500) included.
Tailscale Funnel carries `https://sunday.tail1f78d7.ts.net/car` to it on 127.0.0.1:8795, so the
phone reaches it on cellular with no VPN. Every route but `/car/health` needs the voice server's
phone key in `X-Sunday-Key`.

- `server/VoiceServer.py` also loads `CarGateway.py`, for `truck_intent`, beside the server's own modules, so no
  file under `phone/` but `requirements.txt` may share a path with one under `server/`.
- `phone/services/trucks/TruckService.py`: one truck command or status read through Uconnect
  (py-uconnect); prints one JSON line. `phone/utils/trucks/TruckStatusUtility.py` words a status read.
- `phone/services/briefings/`: the spoken drive briefing, built with no model.
- `phone/services/feeds/HomeFeedService.py`: the app's live picture, sent as it changes.
- `phone/constants/cars/CarConfig.py`: shared paths and times. `phone/services/files/CarFileService.py`: JSON files and the log.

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

## Chats

    GET  /car/chat/list                       the chats, newest first, which are being answered, and the models
    POST /car/chat/open, /delete  {id}        one chat's lines and the reply being written; the list without it
    POST /car/chat/send  {id, text, model, private}   starts a reply and returns its id ("" starts a chat)
    GET  /car/chat/events?reply=<id>&after=<n>    what happens in the reply, past the first n things
    POST /car/chat/stop  {reply}              ends a reply early
    POST /car/chat/wake  {model, private}     gets that model ready, followed like a reply
    POST /car/chat/file  {id, file}           a file that chat wrote on the Pi, and no other
    POST /car/chat/begin  {reply, id, text, model, private, place}   a message the Mac or the PC answers itself
    POST /car/chat/push   {reply, id, from, events}    what happened in that reply; says whether to stop
    POST /car/chat/finish {reply, id, answer, session, trouble}   the whole answer, which ends it
    POST /car/chat/import {chat}              a whole chat from a computer that kept its own
    POST /car/chat/dictate    a WAV           its words, {text}
    POST /car/chat/dictating  {s}             holds the wake word at home for s seconds; 0 lets go

- A dictated clip is 16 kHz mono 16-bit WAV, at most 600,000 bytes and 15 seconds. Another format is
  refused with 400 and a longer one with 413 before anything is sent on; 502 means the voice server gave no
  words. Neither the sound nor the words are logged or kept. Whoever dictates renews the hold every 8
  seconds for 20 (Server.md, Dictation, says what it does to the cube). On the Mac and Windows
  `popup/services/dictations/DictationService.js` does that, asks for the microphone, and lets go when the
  dictating stops, the window closes, its page goes or the app quits.
- `phone/services/chats/LocalChatService.py` keeps every device's chats and runs the chat engine, one
  command (`popup/services/chats/ChatCommandService.js`) for each call. `deploy/deploy-phone.sh`
  copies the engine to `~/sunday-phone/popup`. The chats are in `state/chat`.
  A call that changes a chat holds its `turn()`, since an engine command that changes a chat writes it
  whole. A reply written on the Core saves without it, and `is_held()` keeps other saves out until it ends.
- A `model` is an id from the list. Without one it is the local model, and a private chat has no other.
  A wake for a Claude model is answered at once and leaves the PC alone.
- A reply's events are `chat`, `status`, `token`, `step`, `file`, `answer`, then `done` or `error`. `answer`
  puts its text in place of every token before it, and more tokens may follow. It comes when an answer
  was cut off and started over. A device that skips it reads the chat again once the reply is over.
- What is said comes in a request's body and is never logged.
- The engine isn't given the truck's login, which is in the gateway's environment.

## Devices

- `GET /car/devices?status=0` lists every TV and computer, not the thermostats (without `status=0` each says how it is), and `POST
  /car/devices/do {tool, arguments}` runs one device tool (Devices.md). `services/devices/DeviceLinkService.py`
  passes only those tools and their arguments (else 400; 502 when :8796 is silent) and logs the tool name alone.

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
- The words: the weather in the home town (the profile's `home`), today's remaining calendar events, any pipeline follow-up due
  or overdue, a new email from a lead or a partner, and the truck only when a tire is low or range
  is under about 50 miles. At most once per 30 minutes.
- `tools/services/shortcuts/PhoneShortcutService.py --arm` and `--briefing` build the two
  shortcuts. The steps a script can't do, on the phone:
  1. Shortcuts, Automation: when CarPlay connects, run Sunday Briefing Arm.
  2. When Driving Focus turns on, run Sunday Briefing. Turn Ask Before Running and Notify When Run off for both.
  3. Settings, Focus, Driving, While Driving: Automatically (motion), not CarPlay or Bluetooth.

## Truck routine

`phone/CarRoutine.py` starts the truck, then unlocks it once the truck confirms it's running:

    25 6 * * 1-5   python3 ~/sunday-phone/CarRoutine.py run morning
    55 16 * * *    python3 ~/sunday-phone/CarRoutine.py run evening

- **Morning**, weekdays at 6:25. Skipped on New Year's Day, Memorial Day, the Fourth of July,
  Labor Day, Thanksgiving and the Friday after, Christmas Eve and Christmas (a weekend one is
  observed on a weekday), and unless Ram's service last saw the truck within 400 m of home.
- **Evening**, every day at 4:55 PM. Only when Ram's service last saw the truck at work, or, when
  it can't say, the phone is at work.
- Home and work are in `state/places.json`, on the Pi only. A failing Ram service is retried for
  about two minutes. Each slot runs once a day.
- A run holds `state/routine-<slot>.lock` while it lives and writes each command down before sending it. The
  Pi's clock waits up to half an hour for a run already going, then asks again. When that run died, the next
  one does it, or, once a start or unlock may have been sent, sends nothing and ends `unknown`.
- A run on the Pi's clock sends what it did to the phone as a follow-up (a skip only shows in the
  list). A run that can't tell where the truck is ends `unknown`, not skipped: it goes to the phone
  and prints a `decision` status, so the ledger raises it. The app's Run Truck Routine action asks the same way, with where the phone is:

      GET /car/routine?slot=morning|evening&wait=20[&test=1]   headers X-Sunday-Lat, X-Sunday-Lon
      GET /car/routine/result?id=<run>&wait=20

- `test=1` makes every check and sends nothing to the truck. Runs are kept in `state/routine.json`, each
  real one from before it starts.

## What the app draws from

    GET /car/home/stream    the live picture, as server-sent events
    GET /car/followups?after=<n>&wait=<s>, /car/followups/audio?n=<n>
    GET /car/routines       every routine on the Pi, for the widgets

- The live picture is `data.home`: `state` (`live`, `busy` or `calm`), `waiting` (how many
  conversations are waiting on the owner, from the same list the popups get), `working`,
  `finished` and `attention` (failed jobs, sites down, low tires, an event soon, mail).
- It comes from the voice server's `/events` and `/jobs`, the uptime monitor, the truck's last
  status, and the Mac's calendar and mail. Routines come from the voice server's `/routines`, and
  follow-ups from `data/followups.json`.

## On the Pi

    ~/sunday-phone/              phone/, plus venv/ (pip install -r requirements.txt) and state/
    ~/sunday-phone/car-gateway.log   its log
    deploy/sunday-phone.service  runs CarGateway.py; deploy/deploy-phone.sh copies changed files and restarts it
    sudo tailscale funnel --bg --set-path /car http://127.0.0.1:8795

    ./services/trucks/TruckService.py status                    one live read of the truck
    python3 CarRoutine.py plan morning 29.79 -94.91 --when "2026-11-26 06:25"   a decision, offline
