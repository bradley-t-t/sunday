// A roleplay's lines cut to fit a new session, and a reply that left the story or spoke for the owner's character.

// A story sent whole to a new session (another computer, another model, a private chat, a reply that
// failed) can outgrow what the model takes in, and then every turn fails. Past STORY_MAX characters the
// setup up to the scenario card and the newest lines stay whole, the lines between are cut to their
// opening words, and the oldest of those are left out when that is still too much.
const STORY_MAX = 48000;
const STORY_SETUP_MAX = 8;         // the card is in the first lines or it is not looked for
const STORY_CLIP = 240;            // what is kept of a line between the setup and the newest lines
const CARD = /^[\s>*_-]*You[*_]*\s*:/m;
const sizeOf = (lines) => lines.reduce((n, l) => n + l.text.length, 0);
function storyLines(lines) {
  const total = sizeOf(lines);
  if (total <= STORY_MAX) return { lines, left: 0 };
  const card = lines.findIndex((l, i) => i < STORY_SETUP_MAX && l.who !== "you" && CARD.test(l.text));
  const setup = lines.slice(0, card >= 0 ? card + 1 : Math.min(2, lines.length));
  const rest = lines.slice(setup.length);
  let room = STORY_MAX - sizeOf(setup);
  let whole = Math.floor(room * 0.6);
  let i = rest.length;
  const tail = [];
  while (i > 0 && (tail.length === 0 || rest[i - 1].text.length <= whole)) {
    const l = rest[--i];
    tail.unshift(l);
    whole -= l.text.length;
    room -= l.text.length;
  }
  const clipped = [];
  while (i > 0) {
    const l = rest[i - 1];
    const t = l.text.length > STORY_CLIP ? `${l.text.slice(0, STORY_CLIP).trimEnd()} [...]` : l.text;
    if (t.length > room) break;
    clipped.unshift({ ...l, text: t });
    room -= t.length;
    i--;
  }
  const kept = [...setup, ...(i ? [{ left: i, text: "" }] : []), ...clipped, ...tail];
  console.warn(`a long story was cut for a new session: ${total} characters to ${sizeOf(kept)}, ${clipped.length} lines cut short and ${i} left out`);
  return { lines: kept, left: i + clipped.length };
}
// A story reply that speaks for the owner's character or steps out of the story is marked with which it did,
// and the story's next turn is told to put it right, so one slip does not become the story's habit.
// A message in brackets talks to Sunday outside the story, so its reply is not looked at.
const ASIDE = /^\s*[([]/;
const HIS_CARD = /^[\s>*_-]*You[*_]*\s*:[*_\s]*(?:are\s+)?([A-Z][\p{L}'\u2019-]+)/gmu;
const HIS_ACTS = /\byou (feel|felt|decide|decided|say|said|reply|replied|agree|agreed|answer|answered)\b/i;
const LEFT_STORY = /\b(as an ai|an ai (language )?model|a language model|i'?m (claude|an ai|an assistant)|i (can(no|')t|won'?t) (continue|write|go on with) (this|that|the)|out of character|let me know if you('?d like| want)|is there anything else)\b/i;
const SLIP_FIX = {
  spoke: "Your last reply spoke or decided for my character. Leave him to me, and carry on without a word about this.",
  left: "Your last reply stepped out of the story. Stay inside it, and carry on without a word about this.",
};
function slipOf(lines, reply) {
  if (LEFT_STORY.test(reply)) return "left";
  const cards = [...lines.filter((l) => l.who !== "you").map((l) => l.text || ""), reply].flatMap((t) => [...t.matchAll(HIS_CARD)]);
  const name = cards.at(-1)?.[1];
  const narration = reply.replace(/"[^"]*"|\u201c[^\u201d]*\u201d/g, "");
  const speaks = name && new RegExp(`^[\\s>*_]*${name}(\\s+[A-Z][\\p{L}'\u2019-]+)?[*_]*\\s*:`, "mu").test(reply);
  return speaks || HIS_ACTS.test(narration) ? "spoke" : "";
}

module.exports = { storyLines, slipOf, ASIDE, SLIP_FIX };
