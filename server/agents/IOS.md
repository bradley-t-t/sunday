# The iPhone app

`clients/ios` is a personal SwiftUI app, not on the App Store. It talks only to the Pi's car
gateway (`car/CarGateway.py` behind Tailscale Funnel), the same door the Sunday shortcut uses. Its
look follows Design.md: black, white and Liquid Glass, no color of its own, and states told by
symbols and words.

## Listening

- With Always listen on (the default) the mic stays open and iOS shows the orange dot. On-device
  speech recognition waits for "Sunday", and whatever follows up to a pause is the question.
- "Sunday" counts only when it opens what was said: at the start, at the start of a sentence, or
  after a pause. "See you Sunday at the game" across the room is left alone. "Sunday" on its own
  opens the mic for the question.
- The audio session always mixes with other audio and never forces the speaker, so opening the app
  doesn't interrupt music or move it. Music ducks only while Sunday talks, and the phone's speaker
  is used only then, and only when the output would otherwise be the earpiece.
- The `audio` background mode keeps it listening with the phone locked or another app in front,
  as long as iOS lets it hold the audio session. A call, Siri or another app taking the mic stops
  it; the app reopens the mic when the interruption ends. A Live Activity shows while it listens.
- iOS won't let an app start the mic from the background. Once the app is closed it listens again
  the next time it opens (the Action button, the control, a widget or the icon).

## The app

Four tabs: Home, Chat, Truck and Routines. It opens on Home.

- **Home** is what Sunday is doing and what needs the owner: a headline, then Needs you, Working
  on, Thinking about (one to three sentences, rewritten on the Pi within seconds of a change and
  at least every 75 seconds), Finished (jobs from the last two hours) and Today. No navigation and
  no truck buttons. The Pi keeps one live picture (`car/services/feeds/HomeFeedService.py`), with a
  small model writing only the thought. The page draws its kept copy before the first frame, asks
  for a fresh snapshot (`GET /car/home`) and holds a stream open (`GET /car/home/stream`,
  server-sent events). It never waits for a location fix or a model. Times come as epoch seconds
  and are worded on the phone, so a kept copy still reads right.
- **Chat** is the conversation, drawn as Markdown, the newest always in view. A typed question is
  answered as a chat reply (`chat=1`: Markdown, four sentences at most) and nothing about it is
  ever said aloud, its late answer included. A spoken one is answered aloud. The answer's words
  come from the Pi's `X-Sunday-Said` header.
- **Truck** shows the last-known state, range, tires and the Pi's sentence, from `GET /car/status`,
  then Start, Stop, Lock, Unlock, Horn & lights and Refresh. They really go to the truck
  (`GET /car/truck?do=`, through `car/services/trucks/TruckService.py`, up to a minute). Start,
  Stop, Unlock and the horn ask "Are you sure?" first. Below: the routine's two runs, recent runs
  and the holidays the morning run skips, from `GET /car/routine/status`.
- **Routines** lists everything on a clock from `GET /car/routines`: the Core's crontab and timers
  and the scheduled tasks in the cloud. It reloads every 30 seconds and on pull down. A crontab
  routine can be changed from its page: the field messages Claude (`GET /car/routines/chat`), which
  asks about anything unclear and makes the change once the owner agrees; the thread is kept on the
  Pi. Delete routine asks first (`GET /car/routines/delete`). The + opens the same chat for a new
  routine.
- There is no settings screen. The key lives in the Keychain, shared with the widgets.
  `clients/ios/scripts/phone-key.sh` is a build step that puts the Pi's phone key in each build,
  never in the repo.
- Read the gateway's answers loosely: a field that's missing, empty or of another type is left out
  rather than failing the screen, and a missing endpoint says so on its screen.

## Follow-ups

- An answer that takes longer than its question can wait (a lookup, a job, a phone question past
  15 seconds, `PHONE_ANSWER_S`) comes back as a follow-up. The app holds a request open on
  `/car/followups`; each follow-up goes in the thread under the question it answers.
- It is said aloud only while the app is open in front, nothing else is playing, and it answers a
  question spoken to the app in the last three minutes. The answer to a typed question is never
  said. Otherwise it is a notification of at most two sentences (the Pi's `brief`).
- The app never starts talking on its own. An answer that came to nothing is never sent: the Pi
  starts a job that finds the real answer.
- While the app is asleep a background refresh (`com.trentontaylor.sunday.followups`) checks now
  and then and notifies. There is no push: Apple's push needs a paid developer account, and the
  app is signed by a personal team.

## Without the app

A Vocal Shortcut that hears "Sunday" runs the Sunday shortcut, built by
`tools/services/shortcuts/PhoneShortcutService.py`. It dictates the question, asks `/phone` (at
home) or the car gateway, and plays the answer. An answer past 15 seconds (`PHONE_ANSWER_S`) is one
sentence saying it will follow, then a follow-up in the app.

## Truck routine

- The routine runs on the Pi's own clock (Car.md) and its result comes to the app as a follow-up.
- Run Truck Routine is a Shortcuts action for a run by hand. It hands the Pi where the phone is (in
  headers, never the URL) and the Pi decides the rest (`car/CarRoutine.py`). The answer is a
  notification: "Starting your truck", replaced by how it ended. If iOS stops the action early,
  the result comes as a follow-up. With no location from the automation, the app asks for one.
- `sunday://truck-test?slot=morning` (or evening) runs it with Test on: every check and the
  notification, nothing sent to the truck.

## Widgets and controls

`clients/ios/widgets/` is a WidgetKit extension.

- Home Screen: Talk to Sunday (small) and Sunday Status (small, medium): whether the Pi is up and
  the last answer. The widgets don't show the truck.
- Lock Screen: talk and status circles, a last-answer rectangle, and the last answer inline.
- Control Center, the Action button and the Lock Screen control: Talk to Sunday.
- A Live Activity while the mic is open: Listening for "Sunday", Listening, Thinking or Speaking.
- Status comes only from `GET /car/status`, which reads files on the Pi. Never make a widget run
  `TruckService.py`: it would contact Uconnect and wake the truck.
- The App Intents are one step each: Talk to Sunday opens the app listening; Ask Sunday takes a
  question in words; Listen for Sunday opens the app waiting for "Sunday", for a CarPlay automation.

## Building it

On a Mac with Xcode 26, team 4M6Q8K6369, from `clients/ios`:

```sh
scripts/install.sh                        # from Terminal
scripts/gui-run.sh scripts/install.sh     # over SSH, so signing can use the keychain
```

- Or open `clients/ios/Sunday.xcodeproj` in Xcode and run it.
- The Xcode project lists files by name and is generated from `clients/ios/project.yml` by
  XcodeGen. A new Swift file needs `project.yml` updated, then `xcodegen generate`; commit both.
- `clients/ios/scripts/mac-install-main.sh` is what the autodeploy runs on the Mac to build `main`
  and install it on the phone.
- Debug builds take `-demo <state>` in the simulator: `chat`, `chat-empty`, `chat-listening`,
  `chat-thinking`, `chat-speaking`, `chat-trouble`, `truck`, `truck-running`, `truck-done`,
  `routine-runs`, `followup`, `routines`, `routine-detail` or `widgets`. It shows sample data with
  no mic and sends nothing. Add `-bottom` to start long screens scrolled to the end.
