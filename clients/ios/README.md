# Sunday for iPhone

My own SwiftUI app for Sunday, not for the App Store. It talks to the Pi's car gateway (`car/CarGateway.py` behind Tailscale Funnel), the same door the Sunday shortcut uses. It's black, white and Liquid Glass, the look it shares with the Mac and Windows app: system fonts, SF Symbols, light and dark following the phone, and no color of its own. Every screen sits on a soft white-to-gray backdrop (black-to-gray in dark), and the cards of rows, Sunday's bubbles, the truck buttons, the Ask field and the mic are panes of glass over it, with the tab bar and the top bar the system's own glass. The ink is black in light and white in dark, kept for his own bubbles, the main buttons and the mic while it's listening. There's no other color anywhere in the app: whether the Pi is up, the truck's state and how something ended are told by the symbol and the words, with a solid dot for online and a hollow ring for offline, a check, a warning triangle or a cross, and a failure in bold.

## Listening

With Always listen on, which is the default, the mic stays open and iOS shows the orange dot. On-device speech recognition waits for "Sunday" said to it, and whatever follows up to a pause is the question. It counts only when it opens what was said: at the start, at the start of a sentence, or after a pause. "See you Sunday at the game" and "Sunday night" in talk across the room are left alone. "Sunday" on its own opens the mic for the question.

The audio session always mixes with other audio and never forces the speaker, so opening the app doesn't interrupt music or move it to another speaker. Music ducks only while Sunday talks, and the phone's speaker is used only then, and only when the output would otherwise be the earpiece.

The `audio` background mode keeps it listening with the phone locked or another app in front, for as long as iOS lets it hold the audio session. A call, Siri or another app taking the mic stops it, and the app reopens the mic when the interruption ends. A Live Activity shows when it's listening. iOS won't let an app start the mic from the background, so once the app is closed it listens again the next time it opens, from the Action button, the control, a widget or the icon.

## The app

There are four tabs: Home, Chat, Truck and Routines, and it opens on Home.

Home is what Sunday is working on and thinking about right now, and what needs him: a headline for what Sunday is doing, then Needs you (a failed job, a site down, low tires, an event starting soon, mail worth reading), Working on (jobs running or waiting, with what each is doing and how long it has run), Thinking about (what's on Sunday's mind, said to him in one to three sentences with what matters to him first; while the page is open the Pi rewrites it within seconds of anything changing and at least every 75 seconds, and each new one blurs in over the last), Finished (jobs that ended in the last two hours, with how they ended) and Today (weather and the next events). It has no navigation and no truck buttons; the other tabs are for those. The Pi keeps one live picture (`car/services/feeds/HomeFeedService.py`), already shaped, with a small model writing the one thought and nothing else, and the page opens instantly: it draws the copy it kept from the last visit before the first frame, asks for a fresh snapshot at once (`GET /car/home`) and holds a stream open behind it (`GET /car/home/stream`, server-sent events), and what arrives replaces the copy in place. It never waits for a location fix or a model. Times are sent as epoch seconds and worded on the phone, so a kept copy still reads right.

Chat is the conversation. His questions are on the right in black (white in dark), Sunday's answers on the left on glass, with the day over each day's first one and the time under each answer. Sunday's words are drawn as Markdown, so the headings, lists and bold it writes for a screen come out drawn and not as asterisks. An answer that came back later as a follow-up says so under it. While a question is being answered, three dots stand in for the answer, and once it's being said, "Speaking" shows under it. Press and hold a bubble to copy it, play the answer again or ask the question again. The newest is always in view. With no conversation yet there's the sun, "Ask Sunday anything" and three suggestions to tap.

At the bottom is the "Ask Sunday" field, with a send button once there's text, and the mic. Tap the mic to talk without the wake word, and tap again to stop. The same tap stops Sunday while it's thinking or speaking. A typed question is answered in text, as a chat reply (`chat=1`: Markdown, four sentences at most), and nothing about it is ever said aloud, its late answer included; a spoken one is answered aloud. What the mic is taking down shows as his next bubble. When something went wrong a strip over the field says why in bold, behind a warning triangle, until it's dismissed. The keyboard goes on a tap outside it, on a scroll, or on the button beside the field. The answer's words come from the Pi's `X-Sunday-Said` header. The top bar has a Home button on the left, on the first screen of every tab but Home, and it takes him to the Home tab.

Truck has the truck's last-known state (locked, unlocked, running, off or unknown), range, tires, when that was and the Pi's sentence about it, all from `GET /car/status`. Under it are the buttons: Start, Stop, Lock, Unlock, Horn & lights and Refresh. They really go to the truck (`GET /car/truck?do=`, through `car/services/trucks/TruckService.py`, which can take up to a minute), so the pressed one shows a spinner, the others wait, and what the Pi answered shows under them with a check or a warning triangle. Start, Stop, Unlock and the horn ask "Are you sure?" first. Then the routine's two runs with when each is next, Recent runs (each run's title, what happened, when, a mark for how it ended and a Test tag on tests) and the holidays the morning run skips, from `GET /car/routine/status`.

Routines is everything that runs on a clock, from `GET /car/routines`: what the Core runs from its crontab and timers, and the scheduled tasks in the cloud, which a computer's Sunday app reads and hands to the Core, as one list with each name in title case, grouped under what's happening and what runs next. One opens to its schedule, when it last ran and runs next, how that run went and what it does. A failed routine is a warning triangle and bold text, and the tab badges how many failed. It reads the list again every 30 seconds and on a pull down.

A routine the Core runs from its crontab can be changed from its page. The field at the foot of it messages Claude about the routine (`GET /car/routines/chat`), which asks about anything unclear and makes the change once he's agreed to it. The thread is kept on the Pi, so it's still there when he comes back. A change takes Claude a couple of minutes, and a spinner and "Working on it" sit under the messages until it answers. Delete routine asks first, then takes it off the Core (`GET /car/routines/delete`). The + in the top bar opens the same chat for a new routine, started by saying what it should do and when, with Start over to clear it. A timer or a routine in the cloud says under it to change it where it lives, and the autodeploy says it can't be deleted from here.

There's no settings screen. The server address, always-listen and the pause that ends a question keep their defaults. The key lives in the Keychain, shared with the widgets. `scripts/phone-key.sh` is a build step that puts the Pi's phone key in each build, never in the repo, so a fresh install just works.

The gateway's answers are read loosely: a field that's missing, empty or of another type is left out rather than failing the screen, and a gateway that doesn't have an endpoint yet says so on that screen.

## Follow-ups

When Sunday takes longer than a question can wait (a lookup, a job, a phone question past 15 seconds), the answer comes back to the phone when it's in. The app holds a request open on the gateway's `/car/followups`, so it hears about one the moment the Pi has it. Each goes in the thread, under the question it answers. It's said aloud only while you're talking to the app: it's open in front of you, nothing else is playing, and it answers the question you said to it in the last three minutes. The answer to a typed question is never said. It's a notification only while the app isn't open in front of you, and the notification sums the answer up in two sentences at most (the Pi's `brief`), without your question. The app never starts talking on its own. An answer that came to nothing is never sent: the Pi starts a job that finds the real answer, and that is what comes. While the app is asleep, a background refresh (`com.trentontaylor.sunday.followups`) looks now and then and notifies. Apple's push needs a paid developer account, and this app is signed by a personal team, so there is none.

## Truck routine

The truck routine runs on the Pi's own clock (weekdays at 6:25 and every day at 4:55pm), and what it did comes to the app as a follow-up; nothing on the phone has to fire. Run Truck Routine is a Shortcuts action for a run by hand, without opening the app. It hands the Pi where the phone is (in headers, never the URL), and the Pi decides and does the rest (`car/CarRoutine.py`). The answer is a notification from Sunday: "Starting your truck" while the truck is asked, replaced by how it ended. If iOS stops the action before the end, the Pi sends the result as a follow-up. With no location from the automation, the app asks for one itself. `sunday://truck-test?slot=morning` (or evening) runs it with Test only on: every check and the notification, nothing sent to the truck.

## Widgets and controls

`widgets/` is a WidgetKit extension.

- Home Screen: Talk to Sunday (small) and Sunday Status (small, medium), which shows whether the Pi is up and the last answer. The widgets don't show the truck.
- Lock Screen: talk and status circles, a last-answer rectangle, and the last answer inline.
- Control Center, the Action button and the Lock Screen control: Talk to Sunday.
- A Live Activity while the mic is open, with the sun and what the voice is doing in the same words as the app: Listening for "Sunday", Listening, Thinking or Speaking.

They're black and white like the app: the sun and the mic in black on a pale pane in light, in white on a dark one in dark, and the Live Activity's sun white on a black disc, the way the icon draws it. In the clear and tinted Home Screen looks iOS takes the pane away and draws its own glass. Status only comes from `GET /car/status`, which reads files already on the Pi: the last truck status, the last command Sunday sent and the last answer. It never runs `car/services/trucks/TruckService.py`, so a widget never contacts Uconnect or wakes the truck.

The App Intents are one step each, so Shortcuts barely need anything. Talk to Sunday opens the app listening and goes straight on the Action button. Ask Sunday takes a question in words. Listen for Sunday opens the app with the mic waiting for "Sunday", for a CarPlay automation.

## Building it

On a Mac with Xcode 26, team 4M6Q8K6369:

```sh
scripts/install.sh                        # from Terminal
scripts/gui-run.sh scripts/install.sh     # over SSH, so signing can use the keychain
```

Or open `Sunday.xcodeproj` in Xcode and run it. The project is committed. It came from `project.yml` with XcodeGen, so after changing `project.yml` run `xcodegen generate` and commit both.

Debug builds take `-demo <state>` in the simulator, where state is `chat`, `chat-empty`, `chat-listening`, `chat-thinking`, `chat-speaking`, `chat-trouble`, `truck`, `truck-running`, `truck-done`, `routine-runs`, `followup`, `routines`, `routine-detail` or `widgets`. It shows sample data with no mic and sends nothing. Add `-bottom` to start the long screens scrolled to the end.

Built with SwiftUI, WidgetKit, ActivityKit, App Intents and the Speech framework.
