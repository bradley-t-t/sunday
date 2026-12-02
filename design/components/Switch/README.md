# Switch

An on/off setting.

Off, the track is `fill-2` with a white knob; on, the track is ink. On the Mac the knob turns black on the white track in dark (`switch-knob`); the iPhone keeps the system switch with its track in `switch-on` (mid gray in dark). Give it `role="switch"`, `aria-checked` and a label. In Settings the whole row is the control: the row's button carries the role and the state, and its title names it.

## One of several

When only one of a card's rows can be on (who holds the conversation: Core, Realtime or Natural realtime), the rows are not switches, which read as if each could be on alone. The chosen row carries an ink check where the switch would sit and the others carry nothing, as in the platform's own lists. Each row is `role="radio"` with `aria-checked`, and the card is a `radiogroup` named by its heading.

A title with no line under it sits on the middle of its glyph.
