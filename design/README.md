# Sunday

Sunday is black, white and Liquid Glass. Ink is black in light and white in dark, every surface is glass, and the mark is a white sun on a black glass tile. There is one other colour, and only one place it goes: the status dot beside a conversation or a routine, in its list and on Now, which says whether it's in progress or running (green), waiting on him (orange), stopped or failed (red), or at rest (gray). Nothing else is ever coloured: not other status, not errors, not emphasis. The same look runs on the iPhone app, its widgets, and the popup on the Mac and Windows.

Values here are copied from the code: `popup/styles/app.css` for the popup on the Mac and Windows, `clients/ios/app-group/constants/themes/ThemeConstants.swift` and `clients/ios/app/components/glass/Glass.swift` for the iPhone, and `popup/build/logo.svg` for the mark.

## Principles

- **One ink, no hue.** `ink` is the only strong colour. It goes on his own chat bubbles, the main buttons, the selected nav item, a switch that's on, badges, and the mic while it's listening. Everything else is `text`, `text-2` or a film.
- **Colour never means anything alone.** The status dots (`status-working`, `status-waiting`, `status-error`, `status-idle`) are the one place a hue says a state, and even there the word sits beside the dot.
- **Symbols and words first.** Online is a solid ink dot, offline a hollow ring. A result is a check, a warning triangle or a cross, with the words beside it. A failure is said in bold, its warning triangle on a disc of ink.
- **Every surface is glass.** The glass itself is the platform's own: macOS `NSGlassEffectView` behind the window, SwiftUI `.glassEffect(.regular)` on iPhone panels, the system's tab bar and top bar. What Sunday draws on top is a film (`film`, `film-2`), a sheen (`sheen-top` → `sheen-bottom`), a thin specular `edge` and a soft `lift`.
- **Something to bend.** On the iPhone every screen sits on a 3×3 gray mesh backdrop (`backdrop-1` … `backdrop-9`), soft white-to-gray in light and black-to-gray in dark, so the glass has light and shade to refract.
- **Native first.** System fonts, SF Symbols on iPhone, the system's own controls and glass. Light and dark follow the device.
- **Quiet, but alive.** Sunday never starts talking on its own. What it looks into on its own is never said out loud and never sits on a tab; Settings is the one place it shows, as a meter of each pursuit's pull. Motion is short and respects reduced motion.

## Colour

| Token | Light | Dark | Use |
|---|---|---|---|
| `ink` | #000000 | #ffffff | his bubbles, main buttons, selected nav, switch on |
| `on-ink` | #ffffff | #000000 | text and glyphs on ink |
| `text` | #0b0b0c | #f6f6f7 | body text |
| `text-2` | black 56% | white 60% | secondary text |
| `text-3` | black 34% | white 34% | times and placeholders only (fails 4.5:1) |
| `film` / `film-2` | white 42% / 62% | white 7% / 12% | glass surfaces, and their hover or focus |
| `fill` / `fill-2` | black 4.5% / 8.5% | white 6% / 11% | chips, fields, hovers, lead discs |
| `hair` / `hair-2` | black 8% / 13% | white 10% / 16% | row dividers, outlines |

Contrast: `text` and `ink` pass easily in both themes. `text-2` passes on the backdrop and on film. `text-3` does not (about 2.3:1 on white); the source keeps it for timestamps and placeholders, and so should anything built from this.

## Type

System fonts only: SF Pro Text for text and SF Pro Display for titles (`--font-text`, `--font-display`), falling back to `system-ui`. Sizes are small and Mac-like: 13px body, 13.5px bubbles, 14.5px for what Sunday said, 20px bold page titles with -0.015em tracking. Times and counts use tabular figures. On iPhone the app uses the system's Dynamic Type styles (subheadline semibold for section titles, footnote for footers).

## Shape and space

Everything is round. Discs and pills (`radius-full`) for the mark, round buttons, the voice pill, the Ask field and switches; `radius-lg` 16px tiles; `radius-xl` 18px cards and bubbles; `radius-2xl` 22px for the big Now card and the truck hero; `radius-panel` 26px for an iPhone panel. A chat bubble tucks one corner to `radius-xs` on its speaker's side. Spacing runs 4, 8, 12, 14, 16, 18, 26: cards pad 12–14px, the popup's gutter is 12px, iPhone pages have a 16px gutter and 26px between sections.

## Elevation

A glass surface is always `background: var(--sheen), var(--film); box-shadow: var(--edge), var(--lift)` (the `.glass` class). An ink surface takes `ink-edge` and `lift`. There are no other shadows and no heavy ones.

## Motion

Two curves: `--ease` cubic-bezier(0.2, 0, 0, 1) for views arriving, and `--spring` cubic-bezier(0.34, 1.32, 0.5, 1) for presses (buttons scale to 0.92–0.96, tiles to 0.95). Hovers are 0.15s. The level bars follow the mic or the voice; the spinner turns in 8 steps; the live mark breathes to 1.06. All of it stops under reduced motion.

## Voice and words

Sunday is one being, not a stack of parts. Nothing on screen is named by the hardware or the service behind it, and no model is ever named. The words are general, a little science fiction, never a tinkerer's:

| Say | Never |
|---|---|
| **Sunday**, *it* | the assistant, the app, the bot |
| **the Core** (Sunday's own body, at home) | the Pi, the server, the host |
| **Conversations** (sessions running on his machines) | Claude, chats, sessions |
| **Dialogue** (what he and Sunday have said) | conversation, chat history |
| **Operations** (long work Sunday runs) | background jobs, jobs, tasks |
| **In progress** | working on, running |
| **This computer**, **the laptop**, **the desktop**, **a speaker** | Mac, PC, Windows, cube |
| **Natural voice**, **core voice** | ElevenLabs, Kokoro, built-in |
| **Online**, **Not connected**, **Reaching the Core…** | connected to the Pi, can't reach the Pi |
| **Hearing**, **Senses**, **Awake for**, **Mood** | microphone settings, devices, uptime, status |

A conversation's state reads **Needs you**, **In progress**, **Stopped** or **At rest**. Sunday's mood heads the popup when nothing needs him: **Attentive** (something waits on him), **Keeping watch** (he's away), **Resting** (night), **Busy**, or a calm word for the hour (**Calm**, **Curious**, **Content**, **Thoughtful**, **At ease**). Its thoughts are short, plain and its own: "55° and overcast out. Rain likely around 3 PM." "Core at 48°, running light. Awake 55 days."

- Plain, short and in Sunday's own voice. Labels are words he'd say: "Ask Sunday…", "Open Sunday", "Quit on this computer".
- The voice states always read the same on every platform: **Mic off**, **Ready**, **Listening**, **Thinking**, **Speaking**, **Something went wrong**.
- What he asked is shown in quotes; what Sunday said is plain text under it.
- A failure says in bold what went wrong, after its warning triangle.
- Waiting lines say what's actually happening ("Checking your calendar."), never a promise.

## Iconography

- **The mark:** a solid sun with eight short rounded rays, white on a disc of ink (`Logos/sunday-logo.svg`, the app icon in `Logos/sunday-app-icon.png`). In the menu bar and the notification area it moves with the voice, dims when the Core is out of reach, and becomes a struck-through microphone when the mic is off.
- **Mac and Windows:** line icons on a 24-point grid, 1.6 stroke, round caps and joins (`Icons/`). They take the text colour; the files are drawn in black.
- **iPhone:** SF Symbols (`mic.slash`, `exclamationmark.triangle.fill`, `chevron.right`, …).
- No emoji, no illustrations, no coloured icons.

## Components

Previews here use `components/bundle.css`, the popup's classes ported onto these tokens, over the `.backdrop` stand-in for the mesh: Mark, Button, VoicePill, NowCard, AskField, Tile, Card, Bubble, Switch, Nav, Status, ChatList and Thought.

## Layout on the Mac and Windows

All of Sunday on a computer is one popup from its mark: under it from the Mac's menu bar, over it from the Windows notification area. It is 400px wide and at most 640px tall, and widens to 680px for the details of an answer; there is no other window. Top to bottom: a header with the mark (or a round back button on a page pushed over the tabs), the page's name in 15px display semibold and one line about it, and the round Settings button; the tabs, a well of glyphs where the one he's on is lifted out as a glass pill with its name beside it, and an ink badge on a tab that has something for him; the page, with a 12px gutter and 14px between blocks; and the Ask field at the foot of every tab and the dialogue. Now is a single column: the Now card only while there's an exchange, with **Ask again** under one Sunday couldn't answer; then a row for each thing going, with the same status dot as its list, how long it has run, its state in bold (**Needs you**, **In progress**, **Running**) leading the step it is on, and the one button that fits it. A centered block replaces the Now card when the mic is off (the Mic off pill, "The microphone is off" and a **Turn it on** button, with the rows still below) or when the Core is out of reach (the Offline pill, "Out of reach" and a spinner). With nothing going it reads "All quiet" under a Ready pill, then the next two things Sunday starts on its own. Conversations and Routines are each a list with search (a clear button takes the place of the "/" key once something is typed), rows under quiet headings with a count on each: Conversations by time, Routines by what's happening and what runs next, under an All/Failing filter; with nothing failing, Failing shows a check and "Nothing is failing". Operations with nothing underway shows its glyph, "Nothing underway" and when it last checked. The selected row is in ink, and picking one pushes its detail over the list: the state pill, a 20px title, fact tiles two to a row, a "where it stands" card and the detail itself (the whole conversation, or what a routine does and the end of its log). Settings is one column: the switches for this computer and for Sunday, who holds the conversation as one of three rows, each with an empty ring and the chosen one filled with ink and a check, the Core's state, then Sunday's attention, a meter for each thing it looks into on its own. While the Core is out of reach the header says "Not connected" and Settings keeps only this computer's switches, the Core card (State "Out of reach", when it was last seen, Version) and a note that Sunday's own settings come back when the Core does. The details of an answer have the question under the title in the header. The truck's result line under the tiles is a check or a warning triangle and the words in bold; while a command runs, its tile stays bright, the others fade, and the line says "Waiting on the truck. This can take up to a minute." While he talks to Sunday with the popup closed, a small caption by the mark shows the mark, the voice pill, who is talking ("You" or "Sunday") and the words; for a moment after the mic is turned off it shows Mic off. Nothing sits alone in a wide row. The real glass under it all comes from the platform: Liquid Glass on the Mac, acrylic on Windows.

## Where this lives

These files are the design system's source, kept in the Sunday repository beside the code they describe, and published as the Sunday design system page. The design upkeep routine on the Core works on them every morning, one change at a time, together with the apps (`ops/design-upkeep.prompt.md`), and `ops/popup-preview/shot.sh` renders the popup with sample data to check a change by eye.
