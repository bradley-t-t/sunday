# The iPhone app

`clients/ios` is a personal SwiftUI app, not on the App Store. It talks only to the Pi's car gateway (`phone/CarGateway.py`
behind Tailscale Funnel), the same door the Sunday shortcut uses. It opens on the Reactor, whose one button opens the chat.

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
- Every spoken question gets a spoken answer, one from Ask Sunday included. The conversation isn't kept on the phone.
- The key lives in the Keychain, shared with the widgets. `clients/ios/scripts/phone-key.sh` is a
  build step that puts the Pi's phone key in each build, never in the repo.
- Read the gateway's answers loosely: a field that's missing, empty or of another type is left out.

## Chat

- `app/views/chats/`: Sunday written to, with what the desktop's chat window has (Project.md) in an iPhone's layout.
  The conversation slides aside to show the chats under it, and how Sunday is, the files and the steps are in the
  Details sheet. `sunday://chat` opens it. The remote button opens Devices (Devices.md), as `sunday://devices` does.
- The title opens the models the Pi lists. The choice is kept on the phone, and an open chat brings its own. Private
  Mode always uses the local one, and a gateway that sends no list gets no menu. A reply comes from its chat's model:
  a Claude model, or the local one, the only one that needs the PC on. Only the title names it. The Pi runs the
  desktop's own chat engine for the phone (`/car/chat/...`, Phone.md), so its tools work on the Pi. The chats are the
  same ones the Mac and the PC show (Project.md). A file written on another computer is listed and can't be opened.
- Once the Pi has the message the reply goes on without the phone. Opening the chat, or a broken stream, picks it up.
- Private Mode's chats are kept on the Pi like the others, encrypted (Project.md), and nothing of them is kept on the
  phone. The screen is covered while the app isn't in front, so the app switcher has no picture of it.
- The greeting lies over the list of lines: swapping one for the other drops the keyboard. The list opens at its last
  20 lines and adds 20 when scrolling stops near its top. On the chat's own screen only `ChatLines` reads the lines,
  which change on every word; the rest reads `activity`. In a reply only `http` and `https` links open.

## The ring

- `ChatRing` is large behind the greeting and small by the field in an open chat. White or ink at rest, violet
  thinking, blue writing, cyan dictating, when it moves with the mic's real level.
- `ChatRing.metal` is compiled on the phone, so a build needs no Metal toolchain. `project.yml` copies it in a phase of
  its own, as Xcode compiles any it finds among the sources or resources. If that fails the ring is a drawn circle.
- 60 frames a second while something moves, 24 at rest, 12 and nearly still with Reduce Motion. None when it's hidden
  or covered, the app isn't in front, or 15 seconds at rest pass with no touch: it eases to a stop, and back.

## Dictation

- The mic in the chat's field uses the app's one mic engine (`Voice`, through `DictationContext`) and on-device
  recognition, with Always listen on or off. The words go into the field to edit; nothing is sent. A pause doesn't end
  it, and "Sunday" in it wakes nothing.
- The check button or a tap on the words ends it. A call, the Live Activity's Stop, a spoken question or leaving the
  app ends it with the words kept. Opening the menu, another chat or the Reactor cancels it.
- While it runs the Pi keeps the other devices from answering (`DictationContext` holds and lets go).
- When it can't start, a card over the field says why, with Open Settings when that is where to allow it.

## Follow-ups

- An answer that takes longer than its question can wait (a lookup, a job, a phone question past
  15 seconds, `PHONE_ANSWER_S`) comes back as a follow-up. The app holds a request open on
  `/car/followups`.
- It is said aloud, after the news waves, only while the app is in front, nothing else is being said or heard, and it
  answers the last question asked on this phone in the last three minutes. Otherwise it is a notification of at most
  two sentences (the Pi's `brief`), with the app in front too. Tapping it says the whole answer, over anything begun
  before the tap and after anything begun since; Stop, or a tap that stops an answer, drops those tapped before it.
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

- The routine runs on the Pi's own clock (Phone.md) and its result comes to the app as a follow-up.
- Run Truck Routine is a Shortcuts action for a run by hand. It hands the Pi where the phone is (in
  headers, never the URL) and the Pi decides the rest (`phone/CarRoutine.py`). The answer is a
  notification: "Starting your truck", replaced by how it ended. If iOS stops the action early,
  the result comes as a follow-up. With no location from the automation, the app asks for one.
  While a run is already going it says so, and how that one went comes as a follow-up, a skip included.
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
  XcodeGen. It takes whole folders, so a new, moved or deleted file needs only `xcodegen generate`; commit
  the project with it.
- `clients/ios/scripts/mac-install-main.sh` is what the autodeploy runs on the Mac mini to build `main`
  and install it on the phone.
- Debug builds take `-demo <state>` in the simulator: any state in `ReactorState.swift` (`ready`,
  `you`, `needs-you`, ...), or `widgets`. There is no mic and nothing is sent.
- To run it for real in the simulator, add `-endpoint http://127.0.0.1:<port>` for a stand-in
  gateway. Never use a made-up key against the real one: wrong keys lock the phone out.
