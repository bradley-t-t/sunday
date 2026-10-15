"use strict";
// The overlay. One piece of glass at the top centre of the screen the pointer is on: a pill
// while Sunday waits or listens, growing into a card as his words, the work and the answer
// arrive, then folding back. Under it stack the last few exchanges and the work running in the
// background, until he turns to another app. Each piece is a window of its own with the system's glass behind it, opened
// blank from this page and written into from here, so the pieces carry no script of their own.
// This page also owns the connection to Sunday.

const api = window.sunday;
const isMac = !!api.isMac;
const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

// The overlay switch, as the notices show it.
const SHOW_KEYS = isMac ? ["⌥", "Space"] : ["Alt", "Space"];

const MAX_CARDS = 40;
const STATUS_MIN_MS = 700;          // a status line stays this long before the next replaces it
const ANSWER_LINGER_MS = 12000;     // a finished answer stays in the capsule this long
const MIC_OFF_CARD_MS = 8000;       // then Mic Off folds down to a pill
const NOTICE_MS = 2000;
const TASK_DONE_MS = 4000;          // finished work stays in the list this long
const SETTLE_MS = 3000;
const LOST_AFTER_MS = 20000;
const SILENT_AFTER_MS = 35000;
const UNREACHABLE_AFTER_MS = 4000;
const HISTORY = 3;
const CARD_W = 600;
const GAP = 10;
const TOP = 10;

// ---------------------------------------------------------------- small helpers

function make(doc, tag, cls, text) {
  const e = doc.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function setText(el, text) {
  text = text ?? "";
  if (el.textContent !== text) el.textContent = text;
}

const pad2 = (n) => String(n).padStart(2, "0");
const timeOf = (ms) => new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const quoted = (s) => (s ? `“${s}”` : "");

function lasted(ms) {
  const s = Math.floor(Math.max(0, ms) / 1000);
  const hh = Math.floor(s / 3600), mm = Math.floor(s / 60) % 60;
  return (hh ? `${hh}:${pad2(mm)}` : String(mm)) + ":" + pad2(s % 60);
}

function keyCaps(doc, keys) {
  const caps = make(doc, "span", "keys");
  for (const k of keys) caps.append(make(doc, "span", "key", k));
  return caps;
}

const CHECK = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.4l2.3 2.3 4.7-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const SCREEN = '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="3" width="12" height="10" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M4.5 6h7" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>';

// ---------------------------------------------------------------- the glass pieces

// Each piece is a window of its own, opened blank from this page and written into from here.
// Its height follows its content; this page measures it and tells the app where it goes.
const pieces = new Map();
const loadMark = Date.now().toString(36);

function openPiece(name, cls) {
  const w = window.open("", `${name}@${loadMark}`);
  if (!w) return null;
  const d = w.document;
  d.open();
  d.write(`<!doctype html><html><head><meta charset="utf-8"><base href="${document.baseURI}">`
    + `<link rel="stylesheet" href="deck.css"><title>Sunday</title></head>`
    + `<body class="glass ${cls}${isMac ? "" : " win"}"><div class="rim"></div><div class="root"></div></body></html>`);
  d.close();
  const p = { name, w, d, root: d.querySelector(".root"), placed: undefined };
  new w.ResizeObserver(relayout).observe(p.root);
  d.fonts.ready.then(relayout);
  pieces.set(name, p);
  return p;
}

// A card: the orb and the state on top, the question, what is said, and what is being done.
function cardView(doc) {
  const el = make(doc, "div", "card");
  const top = make(doc, "div", "top");
  const v = {
    el,
    orb: make(doc, "span", "orb"),
    glyph: make(doc, "span", "glyph"),
    label: make(doc, "span", "label"),
    right: make(doc, "span", "right"),
    asked: make(doc, "div", "asked"),
    said: make(doc, "div", "said"),
    status: make(doc, "div", "status"),
    track: make(doc, "div", "track"),
    chips: make(doc, "div", "chips"),
    actions: make(doc, "div", "actions"),
  };
  v.glyph.innerHTML = SCREEN;
  v.glyph.hidden = true;
  top.append(v.orb, v.glyph, v.label, make(doc, "span", "grow"), v.right);
  el.append(top, v.asked, v.said, v.status, v.track, v.chips, v.actions);
  return v;
}

// ---- the capsule

const cap = openPiece("capsule", "capsule");
const capView = cardView(cap.d);
cap.root.append(capView.el);
const capWave = make(cap.d, "span", "wave");
const waveBars = [];
for (let i = 0; i < 24; i++) {
  const bar = make(cap.d, "i");
  capWave.append(bar);
  waveBars.push({ el: bar, phase: (i * 1.7) % (Math.PI * 2), env: 0.35 + 0.65 * Math.sin((Math.PI * i) / 23) });
}
const capDots = make(cap.d, "span", "dots");
capDots.append(make(cap.d, "i"), make(cap.d, "i"), make(cap.d, "i"));
const capShow = make(cap.d, "button", "pill-button", "Show Details");
capShow.type = "button";
capShow.addEventListener("click", () => { if (shownCard) reopenDetails(shownCard.id); });
capView.actions.append(capShow);

// ---- the history and the work, on a wide screen

const hist = [];
for (let i = 1; i <= HISTORY; i++) {
  const p = openPiece(`history${i}`, "history");
  const v = cardView(p.d);
  p.root.append(v.el);
  const show = make(p.d, "button", "pill-button", "Show Details");
  show.type = "button";
  show.addEventListener("click", () => { if (v.card) reopenDetails(v.card.id); });
  v.actions.append(show);
  hist.push({ p, v, show });
}

const work = openPiece("work", "work");
const workHead = make(work.d, "div", "work-head");
const workRows = make(work.d, "div", "rows");
work.root.append(workHead, workRows);

// ---------------------------------------------------------------- the exchange cards

// Every query gets its own card, keyed by the id the server puts on each event about it. A card
// shows one state at a time (Listening, Thinking, Answering...), his words as they were heard,
// one plain line of what is being done while it works, and the answer.
const STATES = {
  listening: ["Listening", "listening"],
  thinking: ["Thinking", "thinking"],
  speaking: ["Answering", "speaking"],
  answered: ["Answered", "answered"],
  announcing: ["Announcement", "speaking"],
  announced: ["Announcement", "answered"],
  late: ["Follow-Up", "speaking"],
  lateDone: ["Follow-Up", "answered"],
  idle: ["Sunday", "quiet"],
  stopped: ["Stopped", "quiet"],
  skipped: ["Skipped", "quiet"],
  closed: ["Closed", "quiet"],
  error: ["Couldn't Answer", "alert"],
};
const TONE = { listening: "blue", thinking: "amber", speaking: "green", answered: "green", quiet: "grey", alert: "red" };

const cards = new Map();            // id -> card, oldest first
let current = null;                 // the card the capsule follows
let lastId = null;                  // for events from a server that sends no id
let seq = 0;

function makeCard(id, kind = "question") {
  const card = {
    id, kind, state: "idle", look: "quiet", label: "Sunday", finished: false, audible: false, endState: "idle",
    at: Date.now(), touched: Date.now(), doneAt: 0, you: "", partial: false, earlier: false,
    status: "", statusWant: "", statusAt: 0, statusTimer: null, steps: [], reply: "", filler: false,
    note: "", ear: false, hasCanvas: false, heard: false,
  };
  cards.set(id, card);
  while (cards.size > MAX_CARDS) {
    const old = [...cards.values()].find((c) => c.finished && c !== current);
    if (!old) break;
    cards.delete(old.id);
  }
  return card;
}

function cardFor(id, create, kind) {
  let card = cards.get(id);
  if (!card && create) card = makeCard(id, kind);
  if (card) card.touched = Date.now();
  return card;
}

// When he turns to another app, the stack under the capsule folds away so that app has the
// screen, leaving the pill; the next time Sunday listens, or the overlay is turned on, it comes back.
let folded = false;
api.onToggleMode((to) => {
  if (to !== "focus" || folded) return;
  folded = true;
  dirty();
});

function follow(card) {
  if (current !== card) {
    current = card;
    api.followCursor();
  }
  dirty();
}

function setState(card, state) {
  const [label, look] = STATES[state] || STATES.idle;
  card.state = state;
  card.look = look;
  card.label = label;
  dirty();
}

function setYou(card, text, partial, earlier) {
  card.you = text || "";
  card.partial = !!partial;
  card.earlier = !!earlier;
  if (!partial && text) card.heard = true;
  dirty();
}

function setStatus(card, text) {
  // One plain line of what is being done, each held long enough to read, so a quick run of
  // lookups never flickers past.
  card.statusWant = text || "";
  clearTimeout(card.statusTimer);
  const apply = () => {
    if (card.status === card.statusWant) return;
    card.status = card.statusWant;
    card.statusAt = Date.now();
    if (card.status && card.steps[card.steps.length - 1] !== card.status) card.steps.push(card.status);
    dirty();
  };
  const wait = card.statusAt + STATUS_MIN_MS - Date.now();
  if (!text || wait <= 0) apply();
  else card.statusTimer = setTimeout(apply, wait);
}

function setReply(card, text, filler) {
  card.reply = text || "";
  card.filler = !!filler;
  dirty();
}

function playingState(card) {
  return card.kind === "announce" ? "announcing" : card.kind === "late" ? "late" : "speaking";
}

function active(card) {
  card.finished = false;
  dirty();
}

function finish(card, state) {
  if (!card) return;
  if (!state) {
    state = card.reply && !card.filler
      ? (card.kind === "announce" ? "announced" : card.kind === "late" ? "lateDone" : "answered")
      : "idle";
  }
  card.endState = state;
  setStatus(card, "");
  setState(card, card.audible ? playingState(card) : state);
  card.finished = true;
  card.doneAt = Date.now();
  dirty();
}

let flushQueued = false;
function dirty() {
  if (flushQueued) return;
  flushQueued = true;
  queueMicrotask(() => {
    flushQueued = false;
    render();
  });
}

// ---------------------------------------------------------------- what the capsule shows

let live = { kind: "idle" };
let lingerTimer = null;
let notice = null;                  // { text, until }
let mutedAt = 0;

function liveState() {
  if (!connected && unreachableSaid) return { kind: "offline" };
  if (muted) return { kind: "muted" };
  const c = current;
  if (c && !c.finished) {
    const kind = c.look === "thinking" ? "thinking" : c.look === "speaking" ? "speaking"
      : c.look === "listening" ? "listening" : c.reply ? "speaking" : "listening";
    return { kind, card: c };
  }
  if (c?.audible) return { kind: "speaking", card: c };
  if (c && (c.look === "answered" || c.look === "alert")) {
    const left = c.doneAt + ANSWER_LINGER_MS - Date.now();
    if (left > 0) {
      clearTimeout(lingerTimer);
      lingerTimer = setTimeout(dirty, left + 30);
      return { kind: c.look === "alert" ? "error" : "answered", card: c };
    }
  }
  if (notice && notice.until > Date.now()) return { kind: "notice" };
  return { kind: "idle" };
}

let shownCard = null;               // the card in the capsule, for its Show Details button

function renderCapsule() {
  live = liveState();
  const v = capView, c = live.card;
  shownCard = c || null;
  let tone = "grey", label = "", right = null, asked = "", said = "", size = "", pill = false;
  let status = "", steps = [], partial = false, caret = false;
  switch (live.kind) {
    case "listening":
      tone = "blue"; label = "Listening"; right = capWave;
      said = c.you; partial = c.partial; caret = true; size = "big";
      pill = !c.you;
      break;
    case "thinking":
      tone = "amber"; label = "Thinking"; right = lasted(Date.now() - c.at);
      said = quoted(c.you); size = "mid";
      status = c.status || "Working on it";
      steps = c.steps.filter((s) => s !== c.status).slice(-3);
      break;
    case "speaking":
      tone = "green"; label = c.label === "Sunday" ? "Answering" : c.label; right = capWave;
      asked = c.earlier || c.kind !== "announce" ? quoted(c.you) : "";
      said = c.reply || c.you; size = "big";
      break;
    case "answered":
      tone = "green"; label = c.label;
      right = (c.ear ? (isMac ? "This Mac · " : "Mac · ") : "") + timeOf(c.at);
      asked = quoted(c.you); said = c.reply;
      break;
    case "error":
      tone = "red"; label = "Couldn't Answer"; right = timeOf(c.at);
      asked = quoted(c.you); said = c.note;
      break;
    case "muted":
      tone = "mute"; label = "Mic Off";
      if (Date.now() - mutedAt < MIC_OFF_CARD_MS) {
        said = "Sunday listens only for “unmute” until you turn the microphone back on.";
        clearTimeout(lingerTimer);
        lingerTimer = setTimeout(dirty, mutedAt + MIC_OFF_CARD_MS - Date.now() + 30);
      } else pill = true;
      break;
    case "offline":
      tone = "red"; label = "Can't Reach Sunday"; right = "Reconnecting"; pill = true;
      break;
    case "notice":
      tone = "notice"; label = notice.text; pill = true;
      break;
    default: {
      // Waiting: the last thing he said, or how to start.
      const heard = lastHeard();
      tone = "grey"; label = "Sunday"; pill = true;
      right = heard ? quoted(heard.you) : "Say \u201cSunday\u201d to ask anything";
    }
  }

  // While the details are up, they carry the answer; the capsule comes back for the next question.
  const hide = detailsOpen() && (live.kind === "speaking" || live.kind === "answered");
  cap.d.body.className = `glass capsule${isMac ? "" : " win"}${pill ? " pill" : ""} tone-${tone} kind-${live.kind}`;
  v.orb.className = `orb tone-${tone}`;
  setText(v.label, label);
  // The wave lives in the capsule's own document, so it is told apart by shape, not by class.
  if (right && typeof right === "object" && right.nodeType) {
    if (v.right.firstChild !== right || v.right.childNodes.length !== 1) v.right.replaceChildren(right);
  } else if (live.kind === "offline") {
    v.right.replaceChildren(make(cap.d, "span", null, right), capDots);
  } else if (live.kind === "notice") {
    v.right.replaceChildren(keyCaps(cap.d, SHOW_KEYS));
  } else {
    v.right.replaceChildren();
    setText(v.right, right || "");
  }
  setText(v.asked, asked);
  v.said.className = `said ${size}${c?.filler ? " filler" : ""}`;
  v.said.replaceChildren();
  if (said) {
    if (partial) {
      // The words still being made out are the faint tail of the line.
      const cut = said.lastIndexOf(" ");
      v.said.append(said.slice(0, cut + 1), make(cap.d, "span", "tail", said.slice(cut + 1)));
    } else v.said.append(said);
    if (caret) v.said.append(make(cap.d, "span", "caret"));
  }
  v.orb.hidden = live.kind === "notice";
  v.glyph.hidden = live.kind !== "notice";
  setText(v.status, status);
  v.track.hidden = !status;
  v.chips.replaceChildren(...steps.map((s) => {
    const chip = make(cap.d, "span", "chip");
    chip.innerHTML = CHECK;
    chip.append(s);
    return chip;
  }));
  capShow.hidden = !(c && canShowDetails(c) && live.kind === "answered");
  v.actions.hidden = capShow.hidden;
  return !hide;
}

// ---------------------------------------------------------------- the history

function lastHeard() {
  let last = null;
  for (const c of cards.values()) if (c.you && c.kind !== "announce" && (!last || c.at >= last.at)) last = c;
  return last;
}

function renderHistory(open) {
  const shown = open ? [...cards.values()]
    .filter((c) => c.finished && !c.audible && c.reply && !c.filler && c !== shownCard && (c.look === "answered" || c.look === "alert"))
    .slice(-HISTORY).reverse() : [];
  hist.forEach((h, i) => {
    const c = shown[i];
    h.v.card = c || null;
    if (!c) return;
    const tone = TONE[c.look] || "grey";
    h.p.d.body.className = `glass history${isMac ? "" : " win"} tone-${tone}`;
    h.v.orb.className = `orb tone-${tone}`;
    setText(h.v.label, c.label);
    setText(h.v.right, timeOf(c.at));
    setText(h.v.asked, c.kind === "announce" ? "" : quoted(c.you));
    h.v.said.className = "said";
    setText(h.v.said, c.reply);
    h.v.track.hidden = true;
    h.show.hidden = !canShowDetails(c);
    h.v.actions.hidden = h.show.hidden;
  });
  return shown.length;
}

// ---------------------------------------------------------------- work in progress

const tasks = new Map();            // id -> { id, label, status, started, ended }

function visibleTasks() {
  // A question's own lookup is already in the capsule, so it is not listed again here.
  return [...tasks.values()].filter((t) => !(t.id.startsWith("q-") && cards.has(t.id.slice(2))));
}

function startTask(e) {
  if (tasks.has(e.id)) { updateTask(e); return; }
  tasks.set(e.id, { id: e.id, label: e.label || e.kind || "Working", status: e.status || "", started: Date.now(), ended: 0 });
  dirty();
}

function updateTask(e) {
  const t = tasks.get(e.id);
  if (t && e.status && t.status !== e.status) { t.status = e.status; dirty(); }
}

function endTask(id) {
  const t = tasks.get(id);
  if (!t || t.ended) return;
  t.ended = Date.now();
  dirty();
  setTimeout(() => { tasks.delete(id); dirty(); }, TASK_DONE_MS);
}

const MAX_TASK_ROWS = 4;
function renderWork(open) {
  const list = open ? visibleTasks() : [];
  if (!list.length) return false;
  const d = work.d;
  const running = list.filter((t) => !t.ended).length;
  setText(workHead, running ? `${plural(running, "Task", "Tasks")} Running` : "Done");
  workRows.replaceChildren(...list.slice(0, MAX_TASK_ROWS).map((t) => {
    const row = make(d, "div", `task${t.ended ? " done" : ""}`);
    const top = make(d, "div", "line");
    top.append(make(d, "span", "dot"), make(d, "span", "what", t.label), make(d, "span", "grow"),
      make(d, "span", "elapsed", t.ended ? "Done" : lasted(Date.now() - t.started)));
    row.append(top);
    if (t.status && t.status !== t.label) row.append(make(d, "div", "detail", t.status));
    row.append(make(d, "div", "track"));
    return row;
  }));
  return true;
}

// ---------------------------------------------------------------- placing the pieces

let layoutQueued = false;
function relayout() {
  if (layoutQueued) return;
  layoutQueued = true;
  setTimeout(() => { layoutQueued = false; layout(); }, 0);
}

function measure(p, width) {
  p.root.style.width = width == null ? "" : `${width}px`;
  const r = p.root.getBoundingClientRect();
  return { width: Math.ceil(r.width), height: Math.ceil(r.height) };
}

function place(p, rect) {
  const key = rect ? `${Math.round(rect.x)},${Math.round(rect.y)},${Math.round(rect.width)},${Math.round(rect.height)}` : "";
  if (p.placed === key) return;
  const showing = !!rect && !p.placed;
  p.placed = key;
  if (showing && !reduced.matches) {
    p.root.animate([{ opacity: 0, transform: "scale(0.97)" }, { opacity: 1, transform: "none" }],
      { duration: 220, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" });
  }
  api.place(p.name, rect ? { x: Math.round(rect.x), y: Math.round(rect.y), width: Math.round(rect.width), height: Math.round(rect.height) } : null);
}

let wants = { capsule: false, history: 0, work: false };
let lastDetails = "";
function layout() {
  const W = window.innerWidth, H = window.innerHeight;
  if (!W || !H) return;
  const cw = Math.min(CARD_W, W - 48);
  let y = TOP;
  if (wants.capsule) {
    const pill = cap.d.body.classList.contains("pill");
    const s = measure(cap, pill ? null : cw);
    place(cap, { x: (W - s.width) / 2, y, width: s.width, height: s.height });
    y += s.height + GAP;
  } else place(cap, null);

  // The details come down under the capsule, as wide as the screen allows.
  const dw = Math.min(1080, W - 80);
  const details = { x: (W - dw) / 2, y: y + (wants.capsule ? 2 : 22), width: dw, height: H - y - 32 };
  const key = JSON.stringify(details);
  if (key !== lastDetails) { lastDetails = key; api.detailsRect(details); }

  const under = !detailsOpen();
  hist.forEach((h, i) => {
    if (under && i < wants.history) {
      const s = measure(h.p, cw);
      place(h.p, { x: (W - cw) / 2, y, width: cw, height: s.height });
      y += s.height + GAP;
    } else place(h.p, null);
  });
  if (under && wants.work) {
    const s = measure(work, cw);
    place(work, { x: (W - cw) / 2, y, width: cw, height: s.height });
  } else place(work, null);
}

window.addEventListener("resize", relayout);

// ---------------------------------------------------------------- drawing

let animating = false;
// A level that moves like speech: two slow waves against each other per bar, so neighbours
// rise and fall together and the whole thing breathes rather than flickers. Drawn only while
// something is being heard or said; nothing on screen claims a level it was never sent.
const level = (phase, t) => 0.5 + 0.5 * Math.sin(t * 0.0061 + phase) * Math.cos(t * 0.0023 + phase * 0.6);

function animate() {
  if (animating) return;
  animating = true;
  requestAnimationFrame(frame);
}

function frame(t) {
  const on = (live.kind === "listening" || live.kind === "speaking") && !reduced.matches;
  for (const b of waveBars) b.el.style.transform = `scaleY(${on ? (0.18 + 0.82 * level(b.phase, t) * b.env).toFixed(3) : 0.18})`;
  if (on) requestAnimationFrame(frame);
  else animating = false;
}

function render() {
  wants = { capsule: renderCapsule(), history: renderHistory(!folded), work: renderWork(!folded) };
  animate();
  relayout();
}

// ---------------------------------------------------------------- the details sheet

let canvasOpenId = null;            // the details up on screen
let lastShownId = null;             // the last details shown, which Show Details brings back
const detailsOpen = () => canvasOpenId != null;
const canShowDetails = (card) => card.hasCanvas && card.id === lastShownId && canvasOpenId !== card.id;

function onCanvas(e) {
  const card = cards.get(e.id);
  if (card) { card.hasCanvas = true; dirty(); }
  api.canvas(e, null);
}

function reopenDetails(id) {
  api.canvasReopen(id, null);
  send({ type: "canvas_state", id, machine, shown: true, reopened: true });
}

api.onCanvasOpen(({ id, open }) => {
  if (open) { canvasOpenId = id; lastShownId = id; }
  else if (canvasOpenId === id) canvasOpenId = null;
  dirty();
});
// Where the details landed, or why they were held back, and when he closed them here: the
// brain takes them down on his other screens and stops listening for "close that".
api.onCanvasReport((r) => send({ type: "canvas_state", id: r.id, machine, shown: r.shown, why: r.why, reopened: !!r.reopened }));
api.onCanvasClosedHere((r) => send({ type: "canvas_closed", id: r.id, by: r.by }));

// ---------------------------------------------------------------- muting and the voice

let muted = false;
let elevenlabs = null;              // unknown until the server says

function setMuted(on) {
  if (!!on && !muted) mutedAt = Date.now();
  muted = !!on;
  dirty();
}

function setVoice(on) {
  elevenlabs = !!on;
  api.voice(elevenlabs);
  dirty();
}

function toggleVoice() {
  if (elevenlabs != null) send({ type: "voice", elevenlabs: !elevenlabs });
}
api.onToggleVoice(toggleVoice);

// ---------------------------------------------------------------- reconciling with the server

// On every (re)connect and every few seconds after, the server sends what is really in
// progress. Anything here that it no longer lists is let go, so a "done" or an "end" lost to a
// restart, a dropped connection or a turn that died can't leave anything stuck. Something heard
// from in the last moment is left alone, since its own events may still be on the way.
function reconcile(e) {
  if (Array.isArray(e.active)) {
    const listed = new Set(e.active.map((t) => t.id));
    for (const id of [...tasks.keys()]) if (!listed.has(id)) endTask(id);
    for (const t of e.active) startTask(t);
  }
  if (Array.isArray(e.live)) {
    const alive = new Set(e.live), playing = new Set(e.playing || []);
    const now = Date.now();
    for (const card of cards.values()) {
      if (now - card.touched < SETTLE_MS || alive.has(card.id)) continue;
      if (!card.finished) finish(card, card.endState === "idle" ? null : card.endState);
      if (card.audible && !playing.has(card.id)) {
        card.audible = false;
        setState(card, card.endState);
      }
    }
  }
  dirty();
}

function letGoOfEverything() {
  // With no server to ask, nothing shown can be trusted to still be going.
  for (const id of [...tasks.keys()]) endTask(id);
  for (const card of cards.values()) {
    if (!card.finished) finish(card, card.endState === "idle" ? null : card.endState);
    if (card.audible) { card.audible = false; setState(card, card.endState); }
  }
}

// ---------------------------------------------------------------- server events

function handle(e) {
  if (e.type === "hello") { reconcile(e); setMuted(e.muted); setVoice(e.elevenlabs); api.light(!!e.light); return; }
  if (e.type === "sync") { reconcile(e); return; }
  if (e.type === "light") { api.light(!!e.on); return; }
  if (e.type === "voice") { setVoice(e.elevenlabs); return; }
  if (e.type === "mute") { setMuted(e.muted); return; }
  if (e.type === "overlay") { api.overlay(!!e.on, e.by || "voice"); return; }
  if (e.type === "canvas_close") { api.canvasClose(e.id, e.by); return; }
  if (e.type === "task") {
    if (e.state === "start") startTask(e);
    else if (e.state === "update") updateTask(e);
    else if (e.state === "end") endTask(e.id);
    return;
  }
  if (e.type === "canvas") { onCanvas(e); return; }
  const id = e.id ?? (e.type === "listening" || e.type === "announce" ? "local-" + ++seq : lastId);
  if (id != null) lastId = id;
  let card;
  switch (e.type) {
    case "listening":
      card = cardFor(id, true);
      card.ear = !!e.ear;
      folded = false;
      setState(card, "listening");
      active(card);
      follow(card);
      break;
    case "partial":
      card = cardFor(id, true);
      if (!card.heard) setYou(card, e.text, true);
      follow(card);
      break;
    case "heard":
      card = cardFor(id, true);
      setYou(card, e.text, false);
      follow(card);
      break;
    case "status":
      card = cardFor(id, true);
      if (e.kind === "filler") {
        // A line said while the answer is worked out: shown as said, until the answer replaces it.
        if (!card.reply || card.filler) setReply(card, e.text, true);
      } else {
        if (card.look !== "speaking") setState(card, "thinking");
        setStatus(card, e.kind === "thinking" || e.text === "Thinking" ? "" : e.text);
      }
      active(card);
      follow(card);
      break;
    case "reply":
      card = cardFor(id, true);
      setStatus(card, "");
      setReply(card, (card.filler ? "" : card.reply) + (card.filler ? String(e.text || "").trimStart() : e.text || ""), false);
      break;
    case "speaking":
      card = cardFor(id, true);
      if (e.ear != null) card.ear = !!e.ear;
      card.audible = true;
      setStatus(card, "");
      setState(card, playingState(card));
      active(card);
      follow(card);
      api.canvasSpeaking({ id, speaking: true });
      break;
    case "spoken":
      card = cardFor(id, false);
      api.canvasSpeaking({ id, speaking: false });
      if (card) {
        card.audible = false;
        if (card.finished) { setState(card, card.endState); card.doneAt = Date.now(); }
      }
      break;
    case "announce":
      card = cardFor(id, true, e.source === "late" ? "late" : "announce");
      card.kind = e.source === "late" ? "late" : "announce";
      setYou(card, e.source === "late" ? e.about || "" : "", false, e.source === "late");
      setReply(card, e.text);
      card.audible = true;
      setState(card, playingState(card));
      active(card);
      follow(card);
      break;
    case "done":
      card = cardFor(id, false);
      api.canvasSpeaking({ id, speaking: false });
      if (!card) break;
      if (e.command === "close") finish(card, "closed");
      else if (e.command === "stop" || e.command === "mute") finish(card, "stopped");
      else if (e.interrupted) finish(card, e.cause === "superseded" || e.cause === "redirect" ? "skipped" : "stopped");
      else if (e.error) {
        finish(card, "error");
        card.note = "Sunday ran into a problem with that one. Ask again.";
      } else finish(card);
      break;
    case "idle":
      if (e.id != null) finish(cardFor(e.id, false));
      // An idle with no id means nothing is in progress anywhere.
      else for (const c of cards.values()) if (!c.finished) finish(c);
      break;
  }
}

// ---------------------------------------------------------------- the connection

let socket = null, machine = "computer", connected = false;
let audioPlaying = false, overlay = null;
let unreachableTimer = null, unreachableSaid = false, everConnected = false;

function send(msg) {
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(msg));
}

// Whether this computer is playing sound, passed on so the server can tell the computer's audio
// apart from his voice; and whether the overlay is drawing, so the brain can answer "overlay on"
// truthfully.
function reportAudio() { send({ type: "audio", machine, playing: audioPlaying }); }
function reportOverlay() { if (overlay) send({ type: "overlay", machine, ...overlay }); }
api.onComputerAudio((playing) => { audioPlaying = playing; reportAudio(); });
api.onOverlayState((state) => {
  if (state?.shown && !overlay?.shown && folded) { folded = false; dirty(); }
  overlay = state;
  reportOverlay();
});
api.onNotice((text) => {
  notice = { text, until: Date.now() + NOTICE_MS };
  setTimeout(dirty, NOTICE_MS + 30);
  dirty();
});

function unreachable() {
  unreachableSaid = true;
  dirty();
}

function reachable() {
  clearTimeout(unreachableTimer);
  unreachableTimer = null;
  unreachableSaid = false;
}

async function connect() {
  const servers = await api.servers();
  machine = await api.machine();
  let i = 0, delay = 1000, heardAt = Date.now(), lostTimer = null;
  const attempt = () => {
    const ws = new WebSocket(servers[i % servers.length]);
    let opened = false;
    ws.onopen = () => {
      opened = true; delay = 1000; socket = ws; heardAt = Date.now();
      clearTimeout(lostTimer); lostTimer = null;
      connected = true;
      reachable();
      everConnected = true;
      api.connection(true);
      reportAudio();
      reportOverlay();
      dirty();
    };
    ws.onmessage = (m) => { heardAt = Date.now(); try { handle(JSON.parse(m.data)); } catch (_) {} };
    ws.onclose = () => {
      if (socket === ws) socket = null;
      connected = false;
      api.connection(false);
      if (!lostTimer) lostTimer = setTimeout(letGoOfEverything, LOST_AFTER_MS);
      // At start the link takes a few seconds to come up, which is not worth a word.
      if (!unreachableTimer && !unreachableSaid) {
        unreachableTimer = setTimeout(unreachable, everConnected ? UNREACHABLE_AFTER_MS : 20000);
      }
      if (!opened) i++;
      dirty();
      setTimeout(attempt, delay);
      delay = Math.min(delay * 2, 15000);
    };
  };
  attempt();
  // The server sends its list every ten seconds; a connection that has gone quiet for much
  // longer is dead even if it hasn't closed, so start it over.
  setInterval(() => {
    if (socket && socket.readyState === WebSocket.OPEN && Date.now() - heardAt > SILENT_AFTER_MS) socket.close();
  }, 5000);
}

// ---------------------------------------------------------------- start

reduced.addEventListener?.("change", dirty);

// The overlay used to have a deck and a focus mode with click-through panels; nothing is
// click-through now, so a setting left from then is cleared.
api.pass(false);
// The elapsed times tick once a second while something is working.
setInterval(() => { if (live.kind === "thinking" || tasks.size) dirty(); }, 1000);
render();
connect();
