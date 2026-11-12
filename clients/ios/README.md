# Sunday for iPhone

A personal SwiftUI app (not for the App Store) that talks to the Pi's car gateway, the
same door the Sunday shortcut uses (`sunday-car/car_gateway.py` behind Tailscale Funnel).
The design is the Figma file "Sunday iOS — Voice First"
(https://www.figma.com/design/ZGsJSffop9oVA5MtEPKYBp).

Voice first:

- **Always listening for "Sunday".** With *Always listen* on (the default) the mic stays open
  (iOS shows the orange dot) and on-device speech recognition waits for the word "Sunday";
  what follows, up to a pause, is the question ("Sunday, is the truck locked?"). Saying just
  "Sunday" opens the mic for the question. The `audio` background mode keeps this going with
  the phone locked or another app in front, for as long as iOS keeps the audio session
  (a phone call, Siri, or another app taking the mic stops it; the app reopens the mic when
  the interruption ends, and a Live Activity shows it is listening). iOS does not let an app
  start the mic from the background, so after the app has been closed it starts listening
  again the next time it opens (the Action button, the control, a widget or the icon).
- The orb is the whole UI: tap it to talk without the wake word, tap again to stop. It
  breathes while waiting, swells with your voice while listening, an arc circles it while
  Sunday thinks, and bars follow Sunday's voice while it talks; the answer's words show as
  captions (the Pi sends them in `X-Sunday-Said`).
- Typing is hidden: the keyboard button (or a swipe up on the orb) opens a text field.
- No buttons for the truck. Truck commands are spoken and go through the Pi's usual routing
  (`car_gateway.py` → `truck.py`). "Sunday, briefing" reads the driving briefing.
- Recent (the clock button) keeps the conversation, with Replay and Retry.
- Settings: always-listen, the pause that ends a question, endpoint and phone key. The key
  lives in the Keychain (shared with the widgets); each build puts the Pi's phone key in the
  app (`scripts/phone-key.sh`, a build step; never in the repo), so a fresh install just works.

Widgets and controls (`SundayWidgets/`, a WidgetKit extension):

- Home Screen: *Talk to Sunday* (small) and *Sunday Status* (small, medium): whether the Pi
  is up, the truck's last-known state, and the last answer.
- Lock Screen: talk (circle), truck (circle), status (rectangle), last answer (inline).
- Control Center / Action button / Lock Screen control: *Talk to Sunday*.
- A Live Activity while the mic is open.

Status comes only from `GET /car/status`, which reads files already on the Pi (the last
truck status read, the last command Sunday sent, the last answer). It never runs truck.py,
so a widget never contacts Uconnect or wakes the truck.

App Intents (one step each, so Shortcuts barely need anything): *Talk to Sunday* (opens the
app listening; put it straight on the Action button), *Ask Sunday* (a question in words),
*Listen for Sunday* (opens the app with the mic waiting for "Sunday", e.g. from a CarPlay
automation).

Build and install on the iPhone (Mac, Xcode 26, team 4M6Q8K6369):

    scripts/install.sh                  # from Terminal
    scripts/gui-run.sh scripts/install.sh   # from SSH, so signing can use the keychain

Or open `Sunday.xcodeproj` in Xcode and run it. The project is committed; it was made from
`project.yml` with XcodeGen, so after changing `project.yml` run `xcodegen generate` and commit both.

Design check in the simulator (Debug builds): launch with `-demo <state>`, where state is
`idle`, `listening`, `thinking`, `speaking`, `type`, `history`, `settings` or `widgets`.
It shows sample data with no mic and nothing sent anywhere.
