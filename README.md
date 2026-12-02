<img src="popup/build/logo.svg" width="120" alt="Sunday" />

# Sunday

A voice assistant on a ThirdReality speaker cube, with the brain on a Raspberry Pi at home. Say "Sunday", ask something, and Claude answers out loud. Speech recognition and the default voice run on the Pi. No Home Assistant, no cloud speech service.

It's built for my house, so the setup assumes my hardware: the cube, the Pi and a Mac. The desktop app (`popup/`) is one popup from Sunday's mark, in the Mac's menu bar and in the Windows notification area; it shows what it heard and puts longer answers on screen, and on the Mac it listens for "Sunday" too. Any other computer with a mic can be one more ear (`clients/mic_ear.py`).

Everything Sunday draws is black, white and Liquid Glass: ink is black in light mode and white in dark, every surface is glass, and the mark is a white sun on a black glass tile.

## What's in here

Everything Sunday lives in this one repo:

- `server/`: the voice server on the Pi, and the checks every answer goes through
- `cube/`: the speaker cube's wake word and audio
- `popup/`: the desktop app, a popup from the Mac's menu bar and the Windows notification area
- `clients/`: the iPhone app (`clients/ios`), extra mic ears, and the Mac's minute push of calendar, mail and presence (`mac_live.py`)
- `design/`: the design system, its tokens and icons, and a preview of every component
- `car/`: the phone and truck gateway behind `https://sunday.tail1f78d7.ts.net/car` (truck commands, briefings, the truck's morning and evening routine)
- `ops/`: the Pi jobs that keep Sunday deployed and healthy on every device (`voice-autodeploy.sh`, `sunday-device-check.py`)
- `deploy/`, `tools/`: deploy scripts and the shortcut builders

## The cube

`cube/sunday_cube.py` runs microWakeWord for "Sunday". It reads both mics plus the speaker reference from the ALSA loopback `hw:0,4`, so SpeexDSP can cancel its own voice and it can hear you while it's talking. It streams cleaned 16 kHz audio to the Pi while listening and plays 48 kHz replies on `hw:0,1`. A sentence starts once 0.3 s is queued. If the network falls behind, playback pauses instead of playing scraps.

## The Pi

`server/voice_server.py` listens on port 8794. Silero VAD finds the end of speech, then Parakeet TDT 0.6B (int8, sherpa-onnx) transcribes it. Claude Code on the Pi answers, with the last six exchanges of the past six hours from `memory.sqlite3` in front of each question so it remembers the conversation, each older than ten minutes marked with its time. Folding a quiet session into the long-term notes leaves those exchanges in place, and a phone question the car gateway answers itself (a truck command or status) goes into the same record.

Kokoro speaks each clause as soon as it's written, turned up 7 dB (`VOICE_TTS_GAIN_DB`) and kept under full scale, since on its own it peaks 7 to 9 dB under it and sounded quiet; the ElevenLabs voice is set to match. You can set a Piper voice in `deploy/voice.conf`, or ask for the ElevenLabs voice. In ElevenLabs mode every clause is in that voice: a slow start is waited out for five seconds and a slow, busy or dropped one is tried once more, and Kokoro says a clause only when ElevenLabs can't be had at all (no key, out of credit, or failing again and again). On 2026-11-18 a 1.5 s limit handed seven clauses in a row to Kokoro, so a reply changed voice halfway.

## Answering fast

Sunday starts answering within two and a half seconds, and nothing is skipped to get there.

`turn_end.py` decides when he's finished talking. A flat 1.8 s of silence cut him off every time he paused to think, and that wait sits in front of transcription, so every answer started 1.8 s after his last word. Now a listen can end sooner, but only when the punctuated transcript reads finished and Smart Turn v3 hears the closing shape of a sentence in the last 8 s of audio. Under 0.5 s of silence it never ends the turn. At 1.8 s it always does. Without onnxruntime or the model file it goes on the words alone and says so.

`instant.py` answers from code what has one right answer: the time, the date, a sum, a unit, the weather at home, a timer. It's strict on purpose. The whole utterance has to be one of those questions with nothing left over, so "what time is the meeting" goes to the model like anything else. A wrong instant answer is worse than a slow right one.

`live.py` keeps what's true right now in `data/live.json`, so most "what's" and "is" questions need no lookup. Once a minute it reads the weather, the truck's last status off the car gateway's files, open browser-error tickets, what the uptime monitor has down, and where he is. Each source stands alone and carries its own timestamp: one that fails keeps its last reading and is tried again next minute, and anything too old to call current is left out of the prompt. `clients/mac_live.py` is the Mac's half, pushed over ssh by a LaunchAgent every minute: the next day and a half of calendar, unread mail in Apple Mail, and whether he's at the machine. Both Mac stores sit behind Full Disk Access, which the python a LaunchAgent starts doesn't have, so it reads them back through the Pi into the Mac's own ssh, which does.

`fast.py` is the rest of it. Model processes are started ahead of time and used once each, since a cold `claude -p` on the Pi spends one to three seconds before it reads a word; they run at a lower priority than the server. A quick voice answers settled knowledge, the conversation and the live picture in about a second while the full agent starts on the same question; it passes on everything else, and code drops anything it says that promises work, so it can't stand in for the agent on a request. When a lookup does run, the waiting line is named from the command running it ("Checking your calendar."), which makes it true by construction. A command it doesn't recognise gets no line at all.

### Several things at once

Every request is judged for whether it's really several separate things ("Is the truck locked, is the error reporter running, and what's the capital of Australia?"). `split.py` does it in two steps: code clears a short request with no joining word in it as one thing at once, and anything else goes to a small model on a warm spare, which answers in under a second and a half on the Pi. It runs beside the answer, never in front of it. When it finds two to four separate things while nothing has been said and the agent has started nothing but reads, the turn on the whole request is let go and each part is answered on a session of its own, side by side, through the same quick voice, agent, speech gate and action check. A line said by code ("Doing all three at once.", "Starting both jobs.") comes first, then the answers in the order he asked them, not the order they come back. One that is ready early waits 1.5 s at most for the parts ahead of it, then is said anyway, and a slow part is said when it lands. They still run side by side, so the slowest part sets the wait instead of the sum of them. Work becomes one job per part. Steps where one needs another's result, and one question that one lookup answers, stay whole. A job with independent parts is told to hand them to helpers that run side by side.

## Talking with it

After any answer the mic stays open 5.5 seconds for him to keep talking without its name. Once he does, he and Sunday are in a conversation, and every window after that stays open 12 seconds (`VOICE_TALK_WINDOW`), until one passes with nothing said, he says goodbye ("that's all", "thanks Sunday", "bye"), or three minutes go by. "Let's talk" starts one at once. The same checks guard those windows as any other: his voice, and words said to Sunday.

Sunday listens all the time unless he turns it off ("always listen" and "only listen when I say your name", Settings in the popup, `/always/on` and `/always/off`; kept in `data/always_listen.json`). One device at a time keeps its mic open while it's quiet, the way it already does while it talks: wherever he showed himself last, the device he last talked to (within ten minutes) or the computer he last typed on or pointed at (within fifteen), whichever was later, and otherwise a home cube while he's home. A cube never listens for him while he's away. Speech it hears is weighed before anything is spent on it: a second of it is scored, and a voice plainly not his (under 0.25, or under 0.10 at the computer he's using that minute, where he's a foot from the microphone) is passed over. Anything else is listened to like a follow-up window, and answered only when it was said to Sunday: its name, an answer to what it just said, or words the directed judge reads as meant for it, told that it listens all the time and most of what it hears is people talking to each other. While a computer is playing sound it waits for its name, as a follow-up window does.

A voice under the voiceprint's line isn't dropped for that alone. His voice on the Mac's microphone scored 0.30 to 0.52 on 2026-12-01, under a line set from the cube, and every follow-up he said there was dropped as someone else's; every other voice the Mac had heard in the two weeks before scored 0.25 or less. Only a voice under 0.25 is someone else's now; between that and the line, what was said decides. The action check still goes by the line.

Who holds the conversation is one of three, switched by voice ("Sunday, switch to Grok", "use the ElevenLabs agent", "go local"), from Settings in the popup (Core, Realtime, Natural realtime), or at `/talk/local`, `/talk/grok` and `/talk/elevenlabs`. It's kept in `data/talk_mode.json` and starts as local (`server/talk.py`):

- local: Sunday's own parts, everything above and below.
- grok: xAI's speech-to-speech model hears what he said as audio and answers in its own voice. It runs push-to-talk, so Sunday decides when he has finished and xAI bills only the audio sent and received. The xAI key never enters the server: `talk.py grok-token`, a subprocess, trades it for an hour's token.
- elevenlabs: an ElevenLabs agent, made on first use and kept in `data/talk_elevenlabs.json`, takes his words as text and answers in Sunday's ElevenLabs voice.

Sunday's ears stay in front of all three: the wake word, which device answers, whose voice it is, the stop and mute words and whether he was talking to Sunday are decided first. Claude does the work in all three: the talk brain's one tool hands a request to Claude through the answer path a spoken question takes, with its lookups, jobs, action check and speech gate, and says what comes back in its own words. An answer Claude hasn't finished in 45 seconds is said in Sunday's own voice when it lands. A talk brain that can't be had (no key, no credit, nothing back in six seconds) costs nothing: Sunday answers the usual way and the log says why. A refusal for money isn't tried again for ten minutes.

## Jobs

Real work doesn't fit in a spoken turn. A change to a site, a fix, research, a pile of checks: the turn starts a job, says in one sentence what it started, and ends. `jobs.py` starts every job the moment it's asked for, all of them side by side, and says what a job found as a late answer when it lands. He can ask what's running, change a job's course while it runs, or stop it, by voice. A change of course is written into the running session and taken at its next tool boundary.

A Mac job whose Mac doesn't answer (asleep, or off the network) waits for it, trying every minute for twelve hours, and starts the moment it's back; only then does it fail.

A job runs on the Pi or on the Mac. A Pi job is a headless Claude Code session in the job's folder, behind `action_gate.py`, judged by the question that started it, which is why that question's turn file is copied to the job and kept fresh: a job an hour in is still answering that question. A Mac job goes to the desk chat if the desk is open and to a headless session over ssh if it isn't, and either way the answer comes back through this list, so it's said once. Everything is in `data/jobs.sqlite3`. Work cut off partway is picked back up, never dropped. A job still running when the server stopped (a deploy, a crash, or the job restarting the server to load its own fix) carries on when the server starts again, on its own Claude session, told to check what's already done before it goes on, and so does one whose session died with an error. Nothing is said about it: he hears the job's end. Only a job cut off three times is said to have failed. One the usage limit stopped waits for it to reset and carries on, tried every half hour for twelve hours. A phone question told its answer would follow, still open when the server stopped, goes to a job that finds the answer and sends it to the phone. Every two minutes the work pickup (`ops/work-pickup.py`, a cron routine on the Pi) asks the server to pick up any job whose work went missing without a word, start what's due, and send again any answer that never reached him. He can also ask for a job that failed or was stopped to be picked back up. A job that ends its turn on a wait of its own ("I'm waiting for the deploy") is told to finish it on the same session, since nothing would come back to it otherwise: on 2026-12-01 one ended on "I'm waiting for the autodeploy to put the change live" and nothing followed. On 2026-12-01 two jobs that restarted the server to load their own fix were cut off by that restart and only said "I was restarted while it was running".

A job's work isn't done until it's live. A job never changes the Pi's running copy (`~/voice-assistant`, `~/sunday-car`) or the autodeploy's checkout (`~/voice-src`): the next release overwrites both, so a hook on the job's edits and commands stops it there and tells it to work in a clone instead, land the change on `develop`, release it and check it on the Pi. Until 2026-12-01 jobs edited the running copy, said they were done, and the next deploy wiped the change: the 6:25 truck start, the end of the turn time limit and the varied waiting lines all went that way. The autodeploy also keeps anything changed there outside a release as a diff before it overwrites it, and the work pickup releases saved work that nobody released (see `ops/`). Before a job's report reaches him, a small model reads it against what he asked, and anything left undone goes back to the job to finish, twice at most. Until then jobs said they were done after part of the work.

Keeping turns short is a hook on the voice sessions, never on the job sessions. It refuses the tool calls that are real work (edits, commits, pushes, pull requests, installs, deploys, service restarts, and any of them over ssh) with a reason the model reads, so it starts a job instead. A turn has no time limit: on 2026-11-30 a 12-second one cut his notification request off with "I ran out of time, ask me again", and nothing started.

## The Mac and Windows

Sunday's sun sits on the right of the menu bar on the Mac and in the notification area on Windows. Clicking it opens one glass popup with everything Sunday; there is no other window, no Dock icon and no hotkey. The sun moves with the voice: its rays rise and fall while Sunday hears or speaks, and a longer ray goes round while it thinks. It's hollow while the Pi can't be reached, and struck through while the mic is off.

The popup's header names the page and says one thing about it, and a row of tabs under it holds the pages, the one he's on lifted out with its name, the others marked with what needs him:

- Now: what Sunday is hearing or saying, then everything going at this moment, each with how long it has run, the step it is on and the one button that fits it: a conversation waiting on him or working, a routine running, the truck while it runs. With nothing going it says what finished lately and what runs next
- Conversations: every conversation, newest first, searchable; one opens over the list with where it stands and the whole conversation, read off the machine it is on
- Routines: everything that runs on a clock, wherever it runs, in one list with each name in title case; one opens over the list with its schedule, its last run and the end of its log
- Operations: the work in progress and the background jobs, which can be stopped
- Truck: its status (a reading older than a remote start lasts never says it's running), the buttons that start, stop, lock, unlock and honk it, and the routine's runs

The dialogue (everything said since Sunday opened here), Settings and the details of an answer open over the tabs with a way back. Command (Control on Windows) and 1 to 5 move between the tabs, comma opens Settings, and Escape goes back or closes the popup. The field at the foot of every tab takes a typed question, answered on the Now tab and not said in the house, and on the Mac the mic beside it starts a listen as if he had said "Sunday". The popup widens for the details of an answer.

While he talks to Sunday with the popup closed, a small glass caption by the sun shows his words and then the answer. An answer with details opens the popup at them by itself without taking the keyboard, and it goes again with them if he never touched it. The glass is the platform's own: macOS's Liquid Glass (`popup/native/glass.m`) and Windows acrylic. On the Mac the popup reaches the voice server and the phone gateway through its one SSH tunnel to the Pi; on Windows it reaches them over the tailnet. Both read the phone key from the Pi over SSH and keep it in memory only.

On screen nothing is named by its hardware or its service: the Pi is the Core, Claude sessions are conversations, background jobs are operations, the Mac and the PC are the laptop and the desktop (or this computer), and the two voices are natural (ElevenLabs) and core (Kokoro). No model is named anywhere.

The conversations are one list, whichever machine each is on: every Claude Code session he's having in the Claude app or a terminal, on the Pi, the Mac or the PC, and Sunday's own background jobs, each with a dot for its state (green working, orange waiting on him, red failed, gray idle). The Pi reads each machine's running sessions every few seconds (`server/chats.py`, over SSH to the Mac and the PC as `desk.ssh` and `pc.ssh` name them) and sends the list to every popup; `/chats` on the voice server serves it too. A chat open in the Claude app but between turns has no process of its own, so it's read from the app's own record instead, as long as it isn't archived and was active in the last day. The runs Sunday and its checks start in the background aren't chats and are left out.

Between exchanges Sunday keeps a rhythm of its own (`server/rhythm.py`). Every four to ten minutes by day, and every twenty to forty at night, it picks something to look into: the conversations, the sky, the day ahead, the truck, the sites, the mail, its operations, or itself (the Pi's temperature, load, memory and uptime). It reads only what's already on hand, the live picture, the conversation list and the jobs, so no model is asked and nothing waits on it. The pick is chance weighed by the hour, by what's going on (a conversation waiting, the truck unlocked, a site down, rain on the way, an event within the hour, him away), and by what it did last. Its thoughts aren't shown on the tabs; whether a pursuit keeps finding something moves its pull, which drifts back toward even over weeks. The pulls and the last thoughts are kept in `data/rhythm.json`, and Settings is where they show: each pursuit's pull as its attention, and its mood ("Attentive", "Keeping watch", "Resting", "Busy" or a calm one for the hour). A new conversation waiting on him wakes it early. It never speaks.

## Which device answers

The cube and the Mac both hear the same "Sunday", so one of them has to let it go. The cube wins, unless he's at the Mac. A wake from the Mac, or from any other ear, is held 400 ms for the cube to report the same word, and stands down if it does, or if a cube in the room is talking or already taking down what he says. When he typed on or pointed at that computer in the last minute it's the other way round: the Mac answers at once, and a cube wake waits 400 ms for the Mac's and lets it go if it comes. Each wake from an ear says how long since he last touched the computer, so that's as fresh as the word. An ear that reports itself away from home skips the wait.

Home or away is the Mac's own reading of the network, every 15 seconds, with no permission asked. macOS hides the Wi-Fi name from apps without Location, so it goes by the home router's hardware address (`voice.home_gateways` in the profile), which the Mac sees three ways: the DHCPv6 server id, the source of the router's IPv6 advertisements, and ARP. ARP alone, which it used until 2026-12-01, loses the router's entry for minutes at a time, and the Mac read as away at home for two days. Where he is overall is the computer he used last: away when that one is off the home network. Announcements and late answers go where he was last, and to a cube only while he's home.

It runs the other way too. A cube wake takes the question off an ear that went ahead on a sound or a far-off word and has heard none of his words yet, since the cube heard the name itself. The one that stands down closes its mic and says nothing.

## The iPhone

`clients/ios` is my own iPhone app, not on the App Store. It keeps the mic open for "Sunday", talks to the Pi through the `car/` gateway, and adds widgets and a Control Center control. Four tabs: Home is what Sunday is thinking and working on right now, a live feed from the Pi (`car/home_feed.py`) that a small model arranges. Chat is the conversation, typed or spoken. Truck has the truck's status, the buttons that start, stop, lock, unlock and honk it through the gateway's `/car/truck`, the routine's schedule and its last runs. Routines is everything that runs on a clock, wherever it runs, in one list grouped by what's happening and what runs next. There's no settings screen: the address it points at, listening for its name and the pause that ends a question keep their defaults, and a Home button on the first screen of the other tabs goes back to Home. A typed question is answered in text, as a chat reply in Markdown, and nothing about it is ever said aloud, its late answer included; a spoken one is answered aloud. It's black, white and Liquid Glass like the rest of Sunday, light and dark following the phone. Its README has the build steps.

The Core's routines can be changed from there too. A field at the foot of a routine's page chats to Claude about it, and once he's agreed to the change it moves the schedule, renames the routine or rewrites what it does. Delete takes it off the Core. The + button makes a new one out of what he says it should do and when. A new routine is a small script cron starts, which hands its instructions back to Claude on the Pi, so its log holds the answer. The voice service can't write the crontab, so every change goes over ssh with the old crontab kept first. A routine that runs a script of its own can have its schedule and its words changed and nothing more, and the deploy that carries every change to the Core can't be touched from the app at all.

Anything that took longer than its question could wait follows up on the phone too, wherever it was asked: a late answer, a job's result, a phone question the phone stopped waiting for. `server/followups.py` keeps each one, and the app holds a request open on the gateway's `/car/followups` until the next one lands. It goes in the app's thread, and it's a notification only while the app isn't open in front of him. The notification sums the answer up in two sentences at most and never repeats his question. A phone question whose answer came to nothing (every answer broke the speech gate's rules, or it failed) is never sent as one: a job finds the real answer, and that is the follow-up. On 2026-11-20 the gate's "I don't have a straight answer for that yet" was sent instead, twice, and nothing came after it. The app says it aloud only while he's talking to it: open in front of him, quiet, and answering the question he said to it in the last three minutes. The answer to a typed question is never said. Anything asked on the phone, and the jobs it starts, answers on the phone alone, not in the house. A late answer is said in the words it was found in: on 2026-11-17 a model that reworded them made up progress on a job that had failed.

Without the app, a Vocal Shortcut (Settings, Accessibility) listens for "Sunday" and runs the Sunday shortcut, which takes down the question, sends it to the Pi's `/phone` and plays the answer. The Pi answers it like a spoken question, through the same checks, keeps it in the conversation, and sends back one audio file in the ElevenLabs voice, or Kokoro's only if ElevenLabs can't be had. The lines it says again and again are kept once made, so they play at once. An answer that takes longer than 15 seconds is one sentence on the phone saying the answer will come to it, worded differently each time and naming what he asked in his own words, and once it's in it's sent to the Sunday app, which follows up with it. It isn't said in the house. A shortcut set off by accident that hears nothing ends in silence. The popup on each computer shows the phone's questions and answers like spoken ones. A key the Pi makes on its first start keeps anyone else on the network from asking.

`tools/phone_shortcut.py` builds the shortcut with that key, signs it and puts it in iCloud Drive, where the phone's Files app opens it. It points at the Pi's home address. Away from home, build it with the Pi's Funnel address, `tools/phone_shortcut.py <out> https://sunday.tail1f78d7.ts.net/car`: the `car/` gateway answers there, runs the truck's commands itself and speaks their answers through the localhost-only `/speak`, and hands everything else to `/phone`.

`tools/phone_shortcut.py --arm` and `--briefing` build the two Sunday Briefing shortcuts. CarPlay often connects while he's still walking up after a remote start, so Arm only asks `/car/briefing/arm` and plays nothing. Briefing asks `/car/briefing` and plays the summary, but only while that arm is fresh. Both files go in `~/Documents/Shortcuts`, or iCloud Drive if that folder is missing.

The truck starts itself on a schedule, on the Pi's own clock: nothing on the phone has to fire, and on 2026-12-01 he said it must not rely on the phone's automations, which he doesn't keep. A cron routine on the Pi runs `car/routine.py`, which starts the truck and unlocks it only once the truck has confirmed it's running: weekday mornings at 6:25, skipped on the holidays he doesn't work and unless the truck is parked at home, and 4:55pm every day, only when the truck is parked at work. Where the truck is comes from Ram's service. Ram's service failed at sign-in for a whole evening on 2026-11-19, so a failed call is tried again for about two minutes. Each slot runs once a day. What it did comes to the app as a follow-up, a notification; a skipped run is only in the Truck screen's list. The app's Run Truck Routine action asks the same way, with where the phone is, for a run by hand.

A script can't make Personal Automations, so three steps stay on the phone:

- When CarPlay connects, run Sunday Briefing Arm.
- When Driving Focus turns on, run Sunday Briefing, with Ask Before Running and Notify When Run off.
- In Settings, Focus, Driving, set While Driving to Automatically, so motion turns it on and not CarPlay or Bluetooth.

## What an answer goes through before it's spoken

Each check is cheap code first, and a Haiku judge only for what code can't settle. The judges are started ahead of time, so a verdict takes about a second. Every judge fails open and logs it. A gate that can't reach its judge never makes Sunday go silent.

`speech_gate.py` has six rules: don't give up without trying another route, don't point to a screen instead of answering, speak as one assistant, don't call work in progress done, don't state a fact no live check this turn backs, and never read machine text. Tracebacks, exit codes and paths are refused in code before any judge sees them. A failed answer goes back for a rewrite, and nothing is said in the meantime.

`brevity.py` holds a reply to four sentences. The system prompt asks for it, and this is what makes it true: the cube's stream stops at the fourth sentence, and a phone answer and the line that goes with something on screen are cut the same way. A reply that isn't English is swapped for one line asking him to ask again, not sent back for a rewrite, which would hold the answer up.

`repeat_guard.py` sits in the one function every line passes through on its way to a speaker, so nothing gets said twice since the last question no matter what produced it. Exact, near-exact and substring repeats are caught in code. A restatement in other words only goes to the judge when enough of its content words were already said.

`barge.py` handles talking over it. Sunday turns itself down instead of stopping, then sorts what you said into stop, redirect ("no, I meant...") or continue. Its own voice leaking through the echo canceller is matched word by word against what it was playing and dropped.

`speaker_id.py` scores every wake against a TitaNet-small voiceprint. That, and only answering its name followed by real words, is how it ignores coughs and the TV. It starts in shadow mode and switches itself to enforcing once it has enough samples and the held-out ones clear the threshold.

## Acting without asking

Sending a message, paying for something and deleting a file are Sunday's to do, no spoken yes first. `action_gate.py` runs as a PreToolUse hook on its own sessions and stands in front of each of those in place of the yes.

One half of it is whose words started the action. The voiceprint's verdict on that turn decides, so a turn it called someone else's (the TV, its own voice coming back) acts on nothing. A question from his phone, or typed at his computer, passes. A voice it isn't sure about is not a refusal, since stopping what he asked for is a failure too, and it goes on to the other half with what was said.

The other half is whether the action makes sense. A separate model that never sees how Sunday reasoned gets his written preferences, his words, the conversation just before and the exact command, then answers go or stop with one plain reason. This is the one check here that fails closed: a reviewer it can't reach stops the action.

Only commands that send, pay, delete or start work are classified, and only where they run. A route written into an `echo`, or into a file a heredoc writes, isn't a command. Lookups and reads go through as fast as ever.

Every decision lands in `data/decisions.jsonl`, and `action_gate.py why` reads the last few back in plain words. The deploy runs its selftest on the Pi and won't restart the server if it fails.

## Running it

Hosts and names come from a profile file: `~/.claude/profile/mtoa.json`, `~/.config/mtoa/mtoa.json`, or whatever `MTOA_CONFIG` points to.

```sh
deploy/deploy-server.sh                        # push the brain to the Pi and restart it
deploy/deploy-cube.sh                          # push the agent to the cube and restart it
tools/ask "What's the weather like on Mars?"   # ask the brain from the Mac
```

`deploy-server.sh` runs the replay tests first and copies nothing if they fail.

Build the desktop app with `npm run dist:mac` or `npm run dist:win` in `popup/`. Every Mac build is signed with the Mac's Apple Development certificate (`popup/build/sign-mac.js`), so macOS keeps the microphone and system audio permissions from one update to the next; an ad hoc build asked for both again after every update until 2026-12-01, and a build with no certificate now fails instead. Its icons and the logo come from `popup/build/icons.py`, which redraws them all; the Mac's is an Icon Composer document (`popup/build/icon.icon`) that the build compiles with Xcode 26's actool into a Liquid Glass icon.

To use another computer as an ear:

```sh
pip install numpy sounddevice websockets pymicro-wakeword
SUNDAY_EAR_DEVICE=kitchen python3 clients/mic_ear.py
```

Don't read `/dev/mtd0` or `/dev/mtd1` on the cube. A raw read of the bootloader locks the flash controller until a power cycle.

<details>
<summary>Environment variables</summary>

| Variable | What it does |
| --- | --- |
| `VOICE_HOST` | Pi to deploy to (default: `host.ssh` in the profile) |
| `VOICE_TTS` | Local voice model, set in `deploy/voice.conf` |
| `SUNDAY_EAR_SERVER` | Brain address for `mic_ear.py` (default: from the profile) |
| `SUNDAY_EAR_DEVICE` | Name the ear goes by (default `mic`) |
| `SUNDAY_EAR_INPUT`, `SUNDAY_EAR_OUTPUT` | Mic and speaker for `mic_ear.py`, by number or name |
| `SUNDAY_EAR_DUPLEX=1` | Keeps listening while it talks, for speakerphones that cancel their own echo |

The other voice, model and timing settings are environment variables at the top of `server/voice_server.py`. The personality is `server/system_prompt.md`.

</details>

## Tests

```sh
python3 server/selftest_replay.py --offline
```

Most modules in `server/` have their own `selftest` or `check` command too, like `python3 server/spoken.py check`.

`server/selftest_mac_wake.py` replays real Mac wakes through the brain on the Pi. Background talk never gets an answer, and "Sunday" followed by a question always does. Deploys stop if it fails:

```sh
cd ~/voice-assistant && VOICE_DATA=$(mktemp -d) venv/bin/python selftest_mac_wake.py
```

`server/selftest_one_answers.py` checks the standdown rules against fake sessions both ways round, so one question can't get two answers. Deploys stop on it too.

`fast.py`, `instant.py`, `live.py` and `jobs.py` each have a `selftest` the deploy runs on the Pi, and `turn_end.py selftest models` runs the end-of-turn rules against the model if it's there. `server/selftest_latency.py` times the answer path question by question through the server's own `/ask`, which is localhost only, says nothing and writes nothing into the conversation. `server/selftest_spoken.py` times the whole thing instead, from his last word to the first sound back, on real wakes replayed the way the Mac sends them. `server/selftest_concurrency.py` starts three jobs and asks two questions without waiting between them, and passes only if none of them waited on another.

Built with Python, sherpa-onnx, Kokoro and Piper on the Pi, Electron for the desktop app, and SwiftUI for the iPhone app.
