# Design

Sunday is black, white and Liquid Glass, the same on the iPhone app, its widgets and the popup on
the Mac and Windows. The values come from the code: `popup/styles/app.css` (Mac and Windows),
`clients/ios/app-group/constants/themes/ThemeConstants.swift` and
`clients/ios/app/components/glass/Glass.swift` (iPhone), `popup/build/logo.svg` (the mark).
Where this file and the code disagree, the code is usually right; bring this file up to it.

- Tokens: `design/tokens.json`. Previews: `design/components/<Name>/preview.html`, drawn with
  `design/components/bundle.css` (the popup's classes on these tokens) over `.backdrop`.
- Check a popup change by eye: `ops/popup-preview/shot.sh` renders it with sample data.
- The design upkeep routine edits this file, `design/` and the apps each morning (prompt in `tools/constants/designs/DesignUpkeepPrompt.md`).

## Principles

- **One ink, no hue.** `ink` is the only strong colour: the owner's chat bubbles, main buttons, the
  selected nav item, a switch that's on, badges, and the mic while listening. Everything else is
  `text`, `text-2` or a film.
- **One hue, one place.** The status dot beside a conversation or a routine, in its list and on
  Now: in progress or running (green), waiting on the owner (orange), stopped or failed (red), at
  rest (gray). Tokens `status-working`, `status-waiting`, `status-error`, `status-idle`. The word
  always sits beside the dot. Nothing else is ever coloured: not other status, errors or emphasis.
  The iPhone uses no hue at all.
- **Symbols and words first.** Online is a solid ink dot, offline a hollow ring. A result is a
  check, a warning triangle or a cross, with words beside it. A failure is said in bold, its
  warning triangle on a disc of ink.
- **Every surface is glass,** the platform's own: macOS `NSGlassEffectView` behind the window,
  SwiftUI `.glassEffect(.regular)` on iPhone panels, the system tab bar and top bar. On top Sunday
  draws a film (`film`, `film-2`), a sheen (`sheen-top` → `sheen-bottom`), a thin `edge` and a
  soft `lift`.
- **Something to bend.** iPhone screens sit on a 3×3 gray mesh (`backdrop-1` … `backdrop-9`).
- **Native first.** System fonts, SF Symbols, system controls and glass; light and dark follow the device.

## Colour

| Token | Light | Dark | Use |
|---|---|---|---|
| `ink` | #000000 | #ffffff | the owner's bubbles, main buttons, selected nav, switch on |
| `on-ink` | #ffffff | #000000 | text and glyphs on ink |
| `text` | #0b0b0c | #f6f6f7 | body text |
| `text-2` | black 56% | white 60% | secondary text |
| `text-3` | black 34% | white 34% | times and placeholders only (about 2.3:1, fails 4.5:1) |
| `film` / `film-2` | white 42% / 62% | white 7% / 12% | glass surfaces, and their hover or focus |
| `fill` / `fill-2` | black 4.5% / 8.5% | white 6% / 11% | chips, fields, hovers, lead discs |
| `hair` / `hair-2` | black 8% / 13% | white 10% / 16% | row dividers, outlines |

## Type, shape, elevation, motion

- System fonts only: SF Pro Text and SF Pro Display (`--font-text`, `--font-display`), falling
  back to `system-ui`. 13px body, 13.5px bubbles, 14.5px for what Sunday said, 20px bold page
  titles at -0.015em. Tabular figures for times and counts. iPhone uses Dynamic Type styles.
- Everything is round: `radius-full` for the mark, round buttons, the voice pill, the Ask field
  and switches; `radius-lg` 16px tiles; `radius-xl` 18px cards and bubbles; `radius-2xl` 22px for
  the Now card and the truck hero; `radius-panel` 26px for an iPhone panel. A bubble tucks one
  corner to `radius-xs` on its speaker's side.
- Spacing runs 4, 8, 12, 14, 16, 18, 26. Cards pad 12–14px; gutters are 12px (popup) and 16px (iPhone, 26px between sections).
- A glass surface is always `background: var(--sheen), var(--film); box-shadow: var(--edge),
  var(--lift)` (`.glass`). An ink surface takes `ink-edge` and `lift`. No other shadows.
- Two curves: `--ease` cubic-bezier(0.2, 0, 0, 1) for views arriving, `--spring`
  cubic-bezier(0.34, 1.32, 0.5, 1) for presses (buttons 0.92–0.96, tiles 0.95). Hovers 0.15s.
  Level bars follow the mic or voice; the spinner turns in 8 steps; the live mark breathes to
  1.06. All of it stops under reduced motion.

## Words

Sunday is one being. Never name the hardware, the service or a model on screen.

| Say | Never |
|---|---|
| **Sunday**, *it* | the assistant, the app, the bot |
| **the Core** | the Pi, the server, the host |
| **Conversations** (sessions on the owner's machines) | Claude, chats, sessions |
| **Dialogue** (what the owner and Sunday have said) | conversation, chat history |
| **Operations** (long work Sunday runs) | background jobs, jobs, tasks |
| **In progress** | working on, running |
| **This computer**, **the laptop**, **the desktop**, **a speaker** | Mac, PC, Windows, cube |
| **Natural voice**, **core voice** | ElevenLabs, Kokoro, built-in |
| **Online**, **Not connected**, **Reaching the Core…** | connected to the Pi, can't reach the Pi |
| **Hearing**, **Senses**, **Awake for**, **Mood** | microphone settings, devices, uptime, status |

- A conversation's state: **Needs you**, **In progress**, **Stopped** or **At rest**.
- Mood heads the popup when nothing needs the owner: **Attentive**, **Keeping watch** (away),
  **Resting** (night), **Busy**, or a calm word for the hour (**Calm**, **Curious**, **Content**,
  **Thoughtful**, **At ease**). Thoughts are short, plain and Sunday's own.
- Voice states read the same everywhere: **Mic off**, **Ready**, **Listening**, **Thinking**,
  **Speaking**, **Something went wrong**.
- Plain, short, sentence case. What the owner asked is in quotes; what Sunday said is plain text
  under it. Waiting lines say what's happening ("Checking your calendar."), never a promise.

## Iconography

- The mark: a solid sun with eight short rounded rays, white on a disc of ink. In the menu bar
  and notification area it moves with the voice, dims when the Core is out of reach, and becomes a
  struck-through mic when the mic is off. Never recolour it, never put it on a colour, and never
  put words beside it but the name Sunday. `popup/services/builds/IconService.py` draws it.
- Mac and Windows: line icons from `popup/components/drawings/DrawingParts.js`, drawn inline on a
  24-point grid, 1.6 stroke, round caps and joins, no fill, in `currentColor`.
- iPhone: SF Symbols. No emoji, no illustrations, no coloured icons.

## Components

- **AskField:** the one text field, "Ask Sunday…". A `fill` pill; on focus `film-2` with the edge
  and a 3px `fill-2` ring. The ink send disc springs in only with text (`ready`). 38px tall.
- **Bubble:** the owner's on the right in ink, Sunday's on the left on glass; bubbles stop at 84%
  width. While an answer comes there is no bubble: a spinner and what Sunday is doing in `text-2`.
- **Button:** glass or ink, never a colour. `pillbtn` 28px glass pill; `pillbtn ink` for the one
  main action in a group; `round` 30px icon disc; `icon-btn` quiet 28px icon; `link` text in
  `text-2`. Disabled is `opacity-disabled`. Icon-only buttons need an `aria-label`.
- **Card:** a titled group, one glass card of rows with hairlines. A row: lead disc (ink while
  running), title, `text-2` detail, `text-3` time. A row's button sits under its time at the right.
- **ChatList:** search, then rows under quiet headings with counts; the picked row is ink. What
  needs the owner is bold `text`, never a hue. Never show which machine a conversation is on.
- **Mark:** 32px with a 19px sun at the popup's head (28/17 in the live caption). Out of reach:
  disc `fill-2`, sun `text-2` (`offline`).
- **Nav:** the popup's tabs (Now, Conversations, Routines, Operations, Truck) as glyphs in a
  `fill` well; the current one is a glass pill with its name. Counts are ink badges. On iPhone the
  same places are the system tab bar.
- **NowCard:** at the top of Now only during an exchange; mic off and out of reach show a centered
  block instead. Asked `text-2` clamped to two lines, Sunday's `text` to five; current step `chip cur`.
- **Switch:** off `fill-2` track, on ink; `role="switch"`, `aria-checked`, a label; the whole
  Settings row is the control. One-of-several rows use an 18px ring filled ink with a check when
  chosen, `role="radio"` in a `radiogroup`.
- **Thought:** a glass card of what Sunday looked into, with the pursuit's icon and "More like this" /
  "Less like this" buttons. Never spoken, never on a tab; Settings ends with a meter per pursuit.
- **Tile:** a glass button three to a row (the truck controls); on, the glyph disc is ink.
  Disabled fades to 0.42. While a truck command runs its tile stays bright and the others fade.
- **VoicePill:** the voice state in words. `fill` at rest; ink with four level bars while hearing
  or speaking; the 8-step spinner while thinking; the warning triangle on trouble.

## Layout on the Mac and Windows

- One popup from the mark, no other window: 400px wide (680px with details), at most 640px tall.
- Top to bottom: header (mark or back button, page name in 15px display semibold, one line,
  Settings button), the tabs, the page (12px gutter, 14px between blocks), the Ask field.
- The dialogue, Settings and an answer's details open over the tabs; a row's detail over its list.
- Lists (Conversations, Routines) have search and headings with counts; Routines has All/Failing.
- While the Core is out of reach the header says "Not connected" and Settings keeps only this
  computer's switches and the Core card.
- Nothing sits alone in a wide row. The glass is the platform's: Liquid Glass, Windows acrylic.
