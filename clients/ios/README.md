# Sunday for iPhone

My own SwiftUI app for Sunday, not for the App Store. It talks to the Pi's car gateway (`sunday-car/car_gateway.py` behind Tailscale Funnel), the same door the Sunday shortcut uses. The design is in [Figma](https://www.figma.com/design/ZGsJSffop9oVA5MtEPKYBp).

## Listening

With Always listen on, which is the default, the mic stays open and iOS shows the orange dot. On-device speech recognition waits for "Sunday" said to it, and whatever follows up to a pause is the question. It counts only when it opens what was said: at the start, at the start of a sentence, or after a pause. "See you Sunday at the game" and "Sunday night" in talk across the room are left alone. "Sunday" on its own opens the mic for the question.

The `audio` background mode keeps it listening with the phone locked or another app in front, for as long as iOS lets it hold the audio session. A call, Siri or another app taking the mic stops it, and the app reopens the mic when the interruption ends. A Live Activity shows when it's listening. iOS won't let an app start the mic from the background, so once the app is closed it listens again the next time it opens, from the Action button, the control, a widget or the icon.

## The screen

The screen is one surface, voice first: the reactor is the orb and fills the middle, and the words, yours while you talk and Sunday's while it answers, are drawn straight on the field under it. There are no cards, no clock and no dock. The look comes from the overlay on the Mac and Windows: the reactor (tick rings, turning arcs with their triangle markers, the spoke ring that moves with the voice and a breathing core), the dark navy field, Orbitron for labels, Rajdhani for words and JetBrains Mono for times. Cyan is listening, sky blue is thinking, mint is answering and red is only for trouble. The Figma page is "v4 — Voice first, overlay look".

Nothing is ever cut off. When a question or answer won't fit under the full-size reactor, the reactor shrinks to the top and the words become a thread: your words on the right, dim in a faint bubble, Sunday's on the left as plain text, the newest at the bottom and scrolled to its start so a long answer reads from the top. Typing is always the thread, with the field over the keyboard like texting, and it stays open after you send. The thread stays up after a long answer until you talk again, swipe down on the small reactor or tap the ring glyph at the bottom. Tapping the last answer on the big screen opens it too.

Tap the reactor to talk without the wake word, tap again to stop. It turns slowly while waiting, speeds up and spikes with your voice, turns sky blue while Sunday thinks and goes mint while it answers. The answer's words come from the Pi's `X-Sunday-Said` header. While waiting, the last answer sits faintly under the prompt.

Typing is behind the small keyboard at the bottom left, or a swipe up, and opens the thread. Earlier is the small clock at the bottom right, or a swipe down. Settings is the small gear at the top right. Those sheets are the only glass. There are no truck buttons. Truck commands are spoken and go through the Pi's usual routing, `car_gateway.py` to `truck.py`, and "Sunday, briefing" reads the driving briefing. Earlier keeps the conversation with Replay and Retry. Always listen is in Settings.

Settings has always listen, the pause that ends a question, the endpoint and the phone key. The key lives in the Keychain, shared with the widgets. `scripts/phone-key.sh` is a build step that puts the Pi's phone key in each build, never in the repo, so a fresh install just works.

## Follow-ups

When Sunday takes longer than a question can wait (a lookup, a job, a phone question past 15 seconds), the answer comes back to the phone when it's in. The app holds a request open on the gateway's `/car/followups`, so it hears about one the moment the Pi has it. Each goes in the thread, under the question it answers. It's said aloud only while you're talking to the app: it's open in front of you, nothing else is playing, and it answers the question you asked it in the last three minutes. Every one is also a notification, with the app in front or not, so the answer is in the thread and in Notification Center. The app never starts talking on its own. An answer that came to nothing is never sent: the Pi starts a job that finds the real answer, and that is what comes. While the app is asleep, a background refresh (`com.trentontaylor.sunday.followups`) looks now and then and notifies. Apple's push needs a paid developer account, and this app is signed by a personal team, so there is none.

## Truck routine

Run Truck Routine is a Shortcuts action that runs without opening the app. Two Time of Day automations use it, both set to run immediately with no notice: weekdays at 6:35 with Routine set to Morning, and every day at 5pm with Evening, each with Location set to Current Location. It hands the Pi where the phone is (in headers, never the URL), and the Pi decides and does the rest (`sunday-car/routine.py`). The answer is a notification from Sunday: "Starting your truck" while the truck is asked, replaced by how it ended. If iOS stops the action before the end, the Pi sends the result as a follow-up. With no location from the automation, the app asks for one itself. `sunday://truck-test?slot=morning` (or evening) runs it with Test only on: every check and the notification, nothing sent to the truck.

## Widgets and controls

`SundayWidgets/` is a WidgetKit extension.

- Home Screen: Talk to Sunday (small) and Sunday Status (small, medium), which shows whether the Pi is up and the last answer. The widgets don't show the truck.
- Lock Screen: talk and status circles, a last-answer rectangle, and the last answer inline.
- Control Center, the Action button and the Lock Screen control: Talk to Sunday.
- A Live Activity while the mic is open.

Status only comes from `GET /car/status`, which reads files already on the Pi: the last truck status, the last command Sunday sent and the last answer. It never runs `truck.py`, so a widget never contacts Uconnect or wakes the truck.

The App Intents are one step each, so Shortcuts barely need anything. Talk to Sunday opens the app listening and goes straight on the Action button. Ask Sunday takes a question in words. Listen for Sunday opens the app with the mic waiting for "Sunday", for a CarPlay automation.

## Building it

On a Mac with Xcode 26, team 4M6Q8K6369:

```sh
scripts/install.sh                        # from Terminal
scripts/gui-run.sh scripts/install.sh     # over SSH, so signing can use the keychain
```

Or open `Sunday.xcodeproj` in Xcode and run it. The project is committed. It came from `project.yml` with XcodeGen, so after changing `project.yml` run `xcodegen generate` and commit both.

Debug builds take `-demo <state>` in the simulator, where state is `idle`, `listening`, `thinking`, `speaking`, `long` (an answer too long for the big orb), `type`, `typelong`, `history`, `settings` or `widgets`. It shows sample data with no mic and sends nothing.

Built with SwiftUI, WidgetKit, ActivityKit, App Intents and the Speech framework.
