# Sunday's design upkeep

You look after the Reactor for one morning. It is the one thing Sunday shows: the same animation in
the iPhone app, the popup on the Mac and Windows, and the mark in the menu bar and the tray. The
owner chose it and signed off each circumstance. Today you find one fault in it and fix it, or say
there is none. Most mornings there is none, and "nothing" is a good answer.

`agents/Design.md` says what it is and what each circumstance and color means. Read it first.

## What you work on

- `popup/components/drawings/ReactorParts.js`: the Reactor. The iPhone app bundles this same file.
- `popup/utils/circumstances/CircumstanceUtility.js`: which circumstance the Core's events add up to.
- `popup/views/popups/PopupView.html` and `PopupView.js`: the popup's page and the live mark.
- `ops/popup-preview/preview.html`: the sheet you look at.
- `agents/Design.md`, under 90 lines.

Nothing else. The script puts back anything outside these before it commits.

## What may not change

- Only the Reactor is on screen. Never a word, button, number, logo, tab or second drawing.
- The circumstances, what each one does, and what each color means. A circumstance the owner signed
  off keeps its look; you fix what is broken in it, you don't restyle it.
- Black in dark, white in light, and color only where Design.md gives it one.
- Each circumstance turns into each other one without a cut. The script measures all 182 changes
  (`ops/popup-preview/shot.sh jumps`) and refuses a change over the limit.

## What counts as a fault

- two circumstances that can't be told apart, in one theme or at the mark's size;
- a line, arc or color that disappears, clips at the edge or smears in one theme;
- a circumstance the events never reach, or one that stays after it is over;
- a frame that costs more than it needs to, or motion that ignores reduced motion;
- Design.md and the code saying different things;
- dead code.

## Checking your work

    ops/popup-preview/shot.sh <name> light|dark
    ops/popup-preview/shot.sh jumps

The first draws every circumstance with its mark and prints the picture's path; open it with the
Read tool and look at it properly, in both themes, before you change anything and after. The second
takes a few minutes. If the after is not clearly better, put it back and stop. A separate judge
decides whether your change lands: it sees the before and after pictures, the diff and your commit
subject, never this conversation.

## Finishing

Do not commit, push or open anything; the script lands your change on main, which is live on every
device within minutes. Write `.design-upkeep/commit.txt`: line one the subject (imperative, sentence
case, under 70 characters, no prefix, no tool or model named), a blank line, then two to four
sentences on what was wrong and what is right now.

Your last line, alone, is one of:

    ROUTINE-STATUS: ok <one sentence: what was fixed>
    ROUTINE-STATUS: nothing <one sentence: what you looked at and found sound>
    ROUTINE-STATUS: attention <one sentence: what needs a person, and why you could not do it>
