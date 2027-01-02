# Sunday

A home voice assistant for one house. Say "Sunday" to a ThirdReality speaker cube, the Mac or the
iPhone, and Claude answers out loud. The brain runs on a Raspberry Pi: speech recognition and the
default voice are local models there, and Claude Code on the Pi does the thinking. There is no Home
Assistant. ElevenLabs is an optional cloud voice (Server.md). Sunday shows one thing everywhere: the Reactor, an animation.

## Where things live

- `server/`: the voice server and everything an answer goes through. Runs on the Pi in `~/voice-assistant`.
- `cube/`: the cube's agent (wake word, echo cancelling, audio in and out). Runs on the cube in `/data/sunday`.
  Its modules all sit under `cube/services/`, the one package name known to be free in the factory's Python.
- `popup/`: the desktop app, the Reactor in a popup from its live mark in the Mac's menu bar and
  the Windows notification area. `popup/services/ears/` is the Mac's wake word.
  Its menu also opens a chat window (`LocalChatService.js` in `popup/services/chats/`): Sunday
  written to instead of spoken to, with the chats on the left and the files and steps on the right.
  Its menu opens a Devices window too (`popup/services/devices/LocalDeviceService.js`, page
  `popup/views/devices/DeviceView.tsx`): every TV and computer, each with a remote for its kind, over
  the same tunnel to the gateway's `/car/devices`.
  - Both windows' pages are React and Tailwind, compiled by `npm run build:pages` into `popup/views/<page>/*.min.*` and
    `fonts/`, which are committed. After any change to it run the build in Deploy.md and commit them.
    The open chat's state is `popup/hooks/chats/useChat.ts`, over `window.chat`
    (`ChatBridgeService.js`). Libraries go in `devDependencies`: nothing is installed beside the app.
  - The chats are kept in one place, the Pi (`~/sunday-phone/state/chat`), and every device fetches
    them from the car gateway (Phone.md). The desktop reaches it through an SSH tunnel of its own
    (`ChatLinkService.js`).
  - `ChatModelConstants.js` is the one list of models. Every device's picker is fed from it: the Pi
    sends it with the chats. A message that names no model, or one not listed, gets the local model.
    So does every message in a private chat, whatever it names.
  - `ChatEngineService.js` writes the replies. Each message runs Claude Code headless, and `ChatStreamService.js`
    reads what it says. The prompts are in `ChatPromptService.js`. The local model (`ChatLocalModelService.js`)
    is served by llama.cpp on the PC (`127.0.0.1:10100` there, an SSH tunnel to `trentons-desktop`
    from anywhere else), started by the engine when it isn't running. The PC keeps it off while the owner is using it and for
    15 minutes after, so a message then goes to Claude and a private chat waits. Claude needs no PC: it answers
    through the owner's long-lived sign-in, the `CLAUDE_CODE_OAUTH_TOKEN` line of
    `~/.claude/config/machine.env` on each computer (`ChatSignInService.js`), read for each reply and never logged or kept.
    A message from the Mac or the PC is answered on that computer, and one from the iPhone on the Pi.
    A message that doesn't ask for a change runs without the writing tools (`ChangeGatePrompt.txt`
    decides, put to the local model for its own replies and to Claude Haiku for Claude's).
    The web search in Claude Code runs on Anthropic's servers, which the local model can't use, so
    `ChatSearchService.js` has Claude Haiku search for it. The local model is asked first whether a
    message needs a search (`SearchGatePrompt.txt`), and the engine runs that one before the answer.
    In a private chat nothing is searched: the answer opens by saying it is from memory.
  - A message the roleplay gate (`RoleplayGatePrompt.txt`, put to the same model as the change gate, at the same time)
    reads with the lines before it as starting or going on with a roleplay gets `RoleplayPrompt.txt` in place of
    Sunday's prompt and runs with no tools, change gate or search, on whichever model the chat uses. Asking for
    something else, or to stop, gets Sunday back. First the story's essentials are settled, then Sunday narrates and
    plays every character but the owner's. Plain text is the owner's character; text in brackets or parentheses is
    direction to the narrator.
  - A tool call a model writes out as text never ran, so `ChatMarkupUtility.js` takes it out of the
    answer, except in a code block. A reply that was nothing else fails.
  - What a chat says of the routines comes from `RoutineService.py brief` on the Pi, which every reply may run.
  - Each answer keeps the model that wrote it, and a chat the last one. A Claude Code session is picked
    up only by the same kind of model, local or Claude. Otherwise the earlier lines go with the message.
  - A reply that fails says why: `unreachable` (the PC), `signedOut` (no Claude sign-in on that computer,
    or a refused one), `limit` (the Claude plan's) or `failed`. What it had said is kept.
  - On the Mac and the PC each reply is a process of its own (`ChatHostService.js`) that hands the Pi
    each word. It goes on when its chat, the window or the app is closed, and any device can follow it.
    A computer asleep writes nothing, and the Pi counts its reply as cut off after 90 quiet seconds.
  - Private Mode has chats of its own, listed only while it is unlocked with the owner's passphrase
    (`ChatVaultService.js`, and `.swift` on the iPhone: the two must agree). Each chat's key is sealed with one vault
    key, which the Pi stores only sealed with the passphrase. The passphrase never leaves the device and nothing can
    recover it. A device sends the vault key in a request's body while it is open; never log, print or store it.
  - A private reply gets no tool that changes anything. What it needs while it runs is in a temporary folder, in memory
    on the Pi, and goes with the reply. The Pi has no swap file, so memory is never written to its card (Pi.md).
  - A chat's files are written in `work/<chat>` on the computer that answered. That folder goes when
    the chat is deleted, or when the app there next fetches the chats.
- `clients/ios/`: the iPhone app, its widgets and its Control Center control.
- `clients/MacLive.py`, with its parts in `clients/mac/`: the Mac's push to the Pi every minute (LaunchAgent): the owner's presence there, and
  the calendar and mail read on the Mac mini. The Pi asks the mini itself while the Mac sleeps.
- `clients/desktop/services/ears/MicEarService.py`: any other computer's mic and speaker as one more ear.
- `phone/`: the car gateway (the iPhone's way in from anywhere, the truck, the drive briefing, the
  truck routine). Runs on the Pi in `~/sunday-phone`.
- `devices/`: the device manager, the house's TVs, computers and thermostats as MCP tools and a command line.
  Runs on the Pi in `~/sunday-devices`.
- `site/`: the assistant behind the chat widget and writing help on taylorurl.com. Runs on the Pi in `~/live-agent`.
- `ops/`: the cron jobs that keep Sunday deployed and healthy. Run on the Pi from copies in `~/bin`.
- `deploy/`: deploy scripts, systemd units, the voice settings and the Pi's own setup (`deploy/pi/`). Run from a checkout.
- `tools/`: the iPhone shortcut builder and a stand-in cube for testing. Run on the Mac.

## How the parts talk

```
cube ─────────── websocket :8794 ──────────┐
Mac popup + ear ─ SSH tunnel (18794) ──────┤
Windows popup ── tailnet ──────────────────┼──> voice server (Pi :8794) ──SSH──> Mac, PC
other ears ───── websocket :8794 ──────────┘          ▲  (chats, desk relay, Mac jobs)
                                                      │ HTTP on 127.0.0.1
iPhone app, shortcuts ── HTTPS, Tailscale Funnel /car ──> car gateway (Pi 127.0.0.1:8795) ──> TruckService.py ──> Uconnect
Mac LaunchAgent (MacLive.py) ── SSH push ──> ~/voice-assistant/data/live-mac.json
```

- **Cube and ears.** One websocket each to the voice server. The device sends 16 kHz mono s16le
  PCM as binary frames and small JSON messages (`hello`, `wake`, `ear`, `playing`, `stopped`, ...).
  The server sends speech back as 48 kHz PCM between JSON messages (`speak_start`, `sentence`,
  `sentence_end`, `speak_end`, `stop_audio`, `duck`, `listen`, ...).
- **One answer per "Sunday".** The cube and the Mac hear the same word, so one stands down. The
  cube wins unless the speaker typed on or pointed at the Mac in the last minute. An ear's wake
  waits 400 ms (`VOICE_EAR_WAIT`) for the cube to report the same word; while the speaker is at the
  Mac, a cube wake waits for the Mac's instead. An ear away from home skips the wait. Home or away
  is the Mac's reading of the network every 15 seconds: the home router's hardware address
  (`voice.home_gateways`) seen in DHCPv6, router advertisements or ARP. Announcements and late
  answers go to the device used last, and to a cube only at home.
- **Popups.** The Mac app reaches the voice server through an SSH tunnel to the Pi; the Windows app
  goes over the tailnet. Both subscribe to the server's `/events` websocket.
- **iPhone.** The app and the shortcuts talk only to the car gateway at
  `https://sunday.tail1f78d7.ts.net/car`, with the phone key in the `X-Sunday-Key` header. The
  gateway runs truck commands itself and passes everything else to the voice server's localhost
  routes (`/phone`, `/phone/text`, `/speak`, `/jobs`, `/routines`, ...).
- **The Macs and the PC.** The server reaches them over SSH (`desk.ssh`, `macbook.ssh` and `pc.ssh` in the profile)
  to list their Claude Code sessions (`ChatService.py`), hand work to the standing desk chat
  (`RelayService.py`), and run jobs. The desk and the jobs are on the Mac mini, which is always on.

## Never

- On the cube, never read `/dev/mtd0` or `/dev/mtd1`. A raw read of the bootloader locks the flash
  controller until a power cycle.
- Never land a change without its review: `main` is live within minutes on the Pi, the iPhone, the
  Mac and the PC (see Deploy.md).

## Checks

```sh
python3 server/__tests__/VoiceServer.test.py replay --offline
```

Most server modules have their own test in a `__tests__` folder beside them, run directly
(`python3 server/utils/spoken_forms/__tests__/SpokenFormUtility.test.py`). The deploy runs the
gating ones on the Pi (Deploy.md).

## Other files

- `.agents/Server.md`: read before changing the voice server, its configuration or its voices.
- `.agents/Deploy.md`: read before landing, deploying, or changing `deploy/` or `ops/`.
- `.agents/Pi.md`: read before changing `site/` or `deploy/pi/`, or rebuilding the Pi or the cube.
- `.agents/Phone.md`: read before changing `phone/` or the iPhone shortcuts.
- `.agents/IOS.md`: read before changing `clients/ios/`.
- `.agents/Devices.md`: read before changing `devices/` or adding a device.
- `.agents/Design.md`: read before changing anything Sunday draws (popup, iPhone, widgets, icons).
