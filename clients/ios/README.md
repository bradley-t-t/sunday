# Sunday for iPhone

My own SwiftUI app for Sunday, not for the App Store. It talks to the Pi's car gateway (`sunday-car/car_gateway.py` behind Tailscale Funnel), the same door the Sunday shortcut uses. The design is in [Figma](https://www.figma.com/design/ZGsJSffop9oVA5MtEPKYBp).

## Listening

With Always listen on, which is the default, the mic stays open and iOS shows the orange dot. On-device speech recognition waits for "Sunday", and whatever follows up to a pause is the question. "Sunday" on its own opens the mic for the question.

The `audio` background mode keeps it listening with the phone locked or another app in front, for as long as iOS lets it hold the audio session. A call, Siri or another app taking the mic stops it, and the app reopens the mic when the interruption ends. A Live Activity shows when it's listening. iOS won't let an app start the mic from the background, so once the app is closed it listens again the next time it opens, from the Action button, the control, a widget or the icon.

## The screen

The look comes from the overlay on the Mac and Windows: the dark field with corner brackets, the reactor (tick rings, heavy arcs, the spoke ring and a breathing core) inside the glass lens, glass panels with a bright rim, and the same type, Orbitron for labels, Rajdhani for text and JetBrains Mono for times. Cyan is listening, sky blue is thinking, mint is answering and red is trouble. The Figma page is "v3 — Overlay style".

Tap the reactor to talk without the wake word, tap again to stop. It turns slowly while waiting, speeds up and spikes with your voice, turns sky blue while Sunday thinks and goes mint while it answers. The caption panel under it shows the state, the question and the answer's words from the Pi's `X-Sunday-Said` header, and the last few answers fade below it. The dock at the bottom has Mic (always listen on or off), Type, Earlier and Settings.

Typing is behind Type, or a swipe up on the reactor. There are no truck buttons. Truck commands are spoken and go through the Pi's usual routing, `car_gateway.py` to `truck.py`, and "Sunday, briefing" reads the driving briefing. Earlier keeps the conversation with Replay and Retry.

Settings has always listen, the pause that ends a question, the endpoint and the phone key. The key lives in the Keychain, shared with the widgets. `scripts/phone-key.sh` is a build step that puts the Pi's phone key in each build, never in the repo, so a fresh install just works.

## Widgets and controls

`SundayWidgets/` is a WidgetKit extension.

- Home Screen: Talk to Sunday (small) and Sunday Status (small, medium), which shows whether the Pi is up, the truck's last known state and the last answer.
- Lock Screen: talk and truck circles, a status rectangle, and the last answer inline.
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

Debug builds take `-demo <state>` in the simulator, where state is `idle`, `listening`, `thinking`, `speaking`, `type`, `history`, `settings` or `widgets`. It shows sample data with no mic and sends nothing.

Built with SwiftUI, WidgetKit, ActivityKit, App Intents and the Speech framework.
