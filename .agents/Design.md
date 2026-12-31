# Design

Sunday shows one thing: the Reactor. The iPhone app's first screen and the popup on the Mac and
Windows are the Reactor on a plain ground: no words, numbers, tabs or logo, and no button but the
iPhone's way into the chat. The chat, a window on the Mac and Windows and a screen on the iPhone, is
the same ink, ground and orange with words in it and a ring of light of its own. The Reactor is drawn
by `popup/components/drawings/ReactorParts.js`, one file for every device (the iPhone app bundles
the same one). Where this file and the code disagree, the code is usually right.

- Look at it: `ops/popup-preview/shot.sh <name> light|dark` draws every circumstance with its mark.
- Measure it: `ops/popup-preview/shot.sh jumps` fails when any circumstance cuts to another.
- The design upkeep routine fixes faults in it each morning (prompt in
  `tools/constants/designs/DesignUpkeepPrompt.txt`). The owner chose the look; only the owner changes it.

## Rules

- **Ink, ground and one accent.** White ink on black when the device is dark, black on white when it
  is light. The accent is the app icon's orange: the Reactor's core, the ring at rest, and every main
  button, picked item and lit key.
- **Color means something.** Orange is Sunday: at rest, talking, working, news. Cyan is the owner.
  Violet is thinking. Yellow needs the owner. Green is finished. Red is trouble, and the line through
  it with the mic off. Out of reach has no color at all. Values: `HEX` in ReactorParts.js, one set per
  ground. `npm run build:pages`, which every pull request runs, fails when a copy of them differs.
- **Direction means something.** The owner's voice comes in from the edge, Sunday's goes out from
  the core.
- **Everything flows.** Every value is a spring and every one-time move lives on its own, so any
  circumstance turns into any other, in any order and at any moment, without a cut.
- **Real voices.** The bars move to the levels the Core measures (`level` and `envelope` on
  `/events`); a made-up voice only when nothing measured it.
- **Calm.** Reduced motion slows it to a third, but the `your-turn` ring always empties in real time.
  The mark in the menu bar and the tray stays still at rest on battery.
- **Words elsewhere.** The menu on the mark (right click), and what the iPhone has to say to
  VoiceOver, are in Title Case or plain sentences. Never name the hardware, the service or a model:
  Sunday, the Core, conversations, operations, this computer. Only the chat names models, where one is picked.

## Circumstances

The first that holds is shown. Worked out from `/events` by
`popup/utils/circumstances/CircumstanceUtility.js` on the Mac and Windows.

| Circumstance | When | What it does |
|---|---|---|
| `offline` | the Core is out of reach | thins out, colorless, one light searching |
| `interrupt` | the owner talks over Sunday | what was going out falls back into the core |
| `news` | Sunday speaks first | two orange waves, then it talks |
| `talking` | Sunday's voice is playing | orange bars stand from the core out |
| `mic-off` | the microphone is off | everything stops, a red line crosses it |
| `name` | it heard its name | snaps inward once, in cyan |
| `you` | the owner is talking | cyan bars hang from the edge in |
| `thinking` | it is working out an answer | the core empties, violet runs round it |
| `working` | it is using a tool, or an operation runs | a light per operation, a segment per finished step |
| `trouble` | an answer failed, for six seconds | its rings drift out of line, red |
| `finished` | work is done, for three seconds | it fills into one ring and flashes green |
| `your-turn` | an answer needs no name now | the cyan ring empties as the time runs out |
| `needs-you` | a conversation waits on the owner | yellow brackets, the core beats twice |
| `ready` | nothing else | an orange core in white, breathing, one light drifting round it |

## Where it lives

- **The popup:** 380 by 380 under the mark, rounded on the Mac by the page (24) and on Windows by
  the system. A press stops Sunday, turns the mic back on, or starts a listen (Mac). A right click,
  on it or on the mark, opens the one menu. Escape closes it.
- **The Devices window:** `popup/views/devices/DeviceView.tsx`, in the chat window's tokens. The devices in
  a panel on the left, or a row of chips over the remote below 760 wide; the picked one on the right. A TV
  is a remote on a raised slab (power lit when on, a d-pad whose pressed side lights, playback, volume and
  channel rockers, the buttons its kind has) beside its apps and inputs as tiles; a computer is a status
  card (battery yellow under a fifth) and its power, volume, open and message. A failed press flashes its
  key trouble red. Restart and Shut Down ask for a second press, in trouble red. The iPhone's is the same
  remote filling the sheet, with apps and typing in a bar under it.
- **The chat window:** `popup/views/chats/ChatView.tsx`, with its parts in `parts/`. Panels of chats and
  details float over the ground behind hairline edges, and the composer has the one soft shadow.
  - One ring (`popup/views/chats/parts/LightRing.tsx`) stands around the greeting, and moves beside
    the composer when a chat has lines: orange at rest and writing, violet thinking, cyan dictating.
    `stage` in ChatTheme.css sizes the ring and the greeting together.
  - Colors, type and corners are tokens in `popup/styles/ChatTheme.css`; take them from there. Its six
    colors are `HEX` in ReactorParts.js, so change both.
  - Moves use the springs in `popup/constants/motions/MotionConstants.ts`. Reduced motion leaves
    only fades.
  - Type is Geist and Geist Mono, shipped with the page.
- **The mark:** `Reactor.mark`, the icon's three arcs and core, the core in the Reactor's color, drawn live from the same
  actor as the popup and sent to the menu bar and the tray. Its ink goes by the menu bar
  (`popup/services/menus/MenuBarInkService.m`) or the taskbar.
- **The app icon:** the Reactor cut down to three arcs and an orange core, in light, dark
  and tinted (`popup/services/builds/IconService.py` draws every size). Windows has only the light one.
- **The iPhone:** `.agents/IOS.md`.
