# The iPhone app

`clients/ios` is a personal SwiftUI app, not on the App Store. It talks only to the Pi's car
gateway (`car/CarGateway.py` behind Tailscale Funnel), the same door the Sunday shortcut uses. It
shows one thing, the Reactor: no tabs, words or buttons.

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

## The Reactor

- The screen is a web view showing `app/components/reactors/ReactorPage.html`, which loads
  `popup/components/drawings/ReactorParts.js`, the desktop's own file, bundled by `project.yml`.
  Never copy it. The web view takes no touches, reloads if its process dies, and stops drawing in
  the background. Black in dark, white in light.
- `app/utils/reactors/ReactorStateUtility.swift` decides the state, and its order is the rule:
  offline, mic-off, talking, interrupt, name, you, thinking or working, trouble, news, finished,
  needs-you, working, ready. `your-turn` is never shown: this app has no time when it hears a
  reply without its name.
- Offline is three failed tries in a row at the home stream. Mic-off waits 1.5 seconds, so a
  change of headphones doesn't flash it, and never shows while Sunday is hearing, thinking or
  talking.
- The moving level is real: the mic's while the owner talks, the player's while Sunday does.
- While the app is in front it holds `GET /car/home/stream` open (`HomeFeedService.swift`). That
  gives needs-you, working and finished, and the widgets' counts.
- Touch: press and hold anywhere to talk, and letting go asks the question. A tap stops Sunday
  while it talks, thinks or listens; any other tap starts listening. Touches within 24 points of the
  top or bottom edge are left to iOS.
- VoiceOver reads one element, "Sunday", with the state in words. Its action is the tap.
- Every answer is spoken, one from Ask Sunday included. The conversation isn't kept on the phone.
- The key lives in the Keychain, shared with the widgets. `clients/ios/scripts/phone-key.sh` is a
  build step that puts the Pi's phone key in each build, never in the repo.
- Read the gateway's answers loosely: a field that's missing, empty or of another type is left out.

## Follow-ups

- An answer that takes longer than its question can wait (a lookup, a job, a phone question past
  15 seconds, `PHONE_ANSWER_S`) comes back as a follow-up. The app holds a request open on
  `/car/followups`.
- It is said aloud, after the news waves, only while the app is in front, nothing else is being
  said or heard, and it answers the last question asked on this phone in the last three minutes.
  Otherwise it is a notification of at most two sentences (the Pi's `brief`), with the app in
  front too. Tapping the notification says the whole answer.
- The app never starts talking on its own. An answer that came to nothing is never sent: the Pi
  starts a job that finds the real answer.
- The app claims each follow-up it gets (`/car/followups/claim`). One nobody claims within 4 s
  (iOS put the app to sleep) is pushed by the Pi through the phone's ntfy app, subscribed to the
  topic in the Pi's `data/ntfy.json` on `https://sunday.tail1f78d7.ts.net:8443`, because Apple
  gives the app's personal team no push. The claim says when it was pushed, and the app then
  shows nothing more. The push's tap opens `sunday://followup/<n>`, which says it in full.
- A background refresh (`com.trentontaylor.sunday.followups`) also checks now and then.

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
- A Live Activity while the mic is open. It shows the state in words and in the colour of the mark's
  core. Needs you and Working fall back to ready ten minutes after the last live picture.
- The mark is `ReactorMark.swift`. A control and the inline widget take only a symbol, so they use
  the ReactorMark symbol in the app's asset catalog, the same drawing.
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
- Debug builds take `-demo <state>` in the simulator: any state in `ReactorState.swift` (`ready`,
  `you`, `needs-you`, ...), or `widgets`. There is no mic and nothing is sent.
- To run it for real in the simulator, add `-endpoint http://127.0.0.1:<port>` for a stand-in
  gateway. Never use a made-up key against the real one: wrong keys lock the phone out.
