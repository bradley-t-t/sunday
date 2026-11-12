# Sunday for iPhone

A personal SwiftUI app (not for the App Store) that talks to the Pi's car gateway, the
same door the Sunday shortcut uses (`sunday-car/car_gateway.py` behind Tailscale Funnel).

What it does:

- Hold the mic to talk (on-device speech recognition), or type.
- Plays the answer as it streams in, through `/car/phone/stream` and `/car/phone/next`.
- Keeps the conversation, with Replay for an answer heard this session and Retry for a failure.
- Truck buttons: start, off, lock, unlock, status (sent as the usual truck sentences, so
  truck.py answers them with no model).
- Briefing button: reads the driving briefing now (`/car/briefing?force=1`).
- Settings: endpoint and phone key. The key lives in the Keychain; each build puts the Pi's
  phone key in the app (`scripts/phone-key.sh`, a build step; never in the repo), and the app
  moves it into the Keychain on first run, so a fresh install just works.
- App Intents: "Talk to Sunday" opens the app listening hands-free (it stops after a pause),
  for the Action button; "Ask Sunday" takes a question from Shortcuts.

Build and install on the iPhone (Mac, Xcode 26, team 4M6Q8K6369):

    scripts/install.sh                  # from Terminal
    scripts/gui-run.sh scripts/install.sh   # from SSH, so signing can use the keychain

Or open `Sunday.xcodeproj` in Xcode and run it. The project is committed; it was made from
`project.yml` with XcodeGen, so after changing `project.yml` run `xcodegen generate` and commit both.
