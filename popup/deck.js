"use strict";
// The deck. A clear layer over the screen, under the panels; every panel is its own window with
// the system's material behind it, written into from here. This page owns the connection to
// Sunday and everything the panels show, so the panels carry no script of their own.
//
// Two modes. The deck: the live exchange as a caption at the bottom centre with the work in
// progress as small cards over it, the status capsule at the top left, the controls down the
// right edge and the earlier answers with the shortcuts at the bottom left. Focus: everything
// folds away but a small bar at the top while Sunday is listening or answering, and a few notes
// at the top right.
//
// With the overlay off nothing is drawn but that small bar, and only while he is speaking to
// Sunday and it answers him: his words as they are heard, then the answer for a moment.

const api = window.sunday;
const isMac = !!api.isMac;
const $ = (id) => document.getElementById(id);
if (!isMac) document.body.classList.add("win");

const KEYS = isMac
  ? { show: ["⌥", "Space"], mode: ["⌃", "⌥", "⇧", "D"] }
  : { show: ["Alt", "Space"], mode: ["Ctrl", "Alt", "Shift", "D"] };
const keyText = (keys) => keys.join(isMac ? "" : "+");

const MAX_CARDS = 40;
const STATUS_MIN_MS = 700;          // a status line stays this long before the next replaces it
const ANSWER_LINGER_MS = 45000;     // an answer stays in the caption this long
const FOCUS_LINGER_MS = 9000;       // and in the focus bar this long
const TASK_DONE_MS = 4000;          // finished work stays in the list this long
const TOAST_MS = 9000;
const SETTLE_MS = 3000;
const LOST_AFTER_MS = 20000;
const SILENT_AFTER_MS = 35000;
const UNREACHABLE_AFTER_MS = 4000;

// ---------------------------------------------------------------- small helpers

// Line icons on a 24-point grid, drawn at 1.5.
const ICONS = {
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
  micOff: '<path d="M15 9.5V6a3 3 0 0 0-5.6-1.5M9 9v2a3 3 0 0 0 4.7 2.5M5.5 11a6.5 6.5 0 0 0 10.4 5.2M18.5 11a6.4 6.4 0 0 1-.6 2.7M12 17.5V21M8.5 21h7M4 4l16 16"/>',
  voice: '<path d="M4 10.5v3M8 7.5v9M12 4.5v15M16 8.5v7M20 10.5v3"/>',
  details: '<path d="M7 3.5h7l4.5 4.5v11a1.5 1.5 0 0 1-1.5 1.5H7A1.5 1.5 0 0 1 5.5 19V5A1.5 1.5 0 0 1 7 3.5z"/><path d="M13.5 3.5V8.5h5M9 12.5h6M9 16h4"/>',
  focus: '<path d="M14.5 4.5v5h5M9.5 19.5v-5h-5M14.5 9.5l5.5-5.5M9.5 14.5L4 20"/>',
  deck: '<path d="M14 4h6v6M10 20H4v-6M20 4l-6.5 6.5M4 20l6.5-6.5"/>',
  pointer: '<path d="M6 4.5l12 5.6-5.2 1.7-1.8 5.3z"/><path d="M12.9 12.2l4.6 4.6"/>',
  sliders: '<path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h7M15 17h5"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="13" cy="17" r="2"/>',
};
const icon = (name) => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;

// The small glyphs in the status pill, on a 16-point grid.
const GLYPHS = {
  micoff: '<path d="M10 6.6V4.2a2 2 0 0 0-3.8-.9M6 6v1.5a2 2 0 0 0 3 1.7M3.8 7.4a4.2 4.2 0 0 0 6.9 3.2M12.2 7.4c0 .6-.1 1.2-.4 1.7M8 11.6V14M2.5 2.5l11 11"/>',
  alert: '<path d="M8 2.2l6.2 11H1.8z"/><path d="M8 6.6v3"/><path d="M8 11.6v.1"/>',
};
const glyph = (name) => `<svg class="glyph ${name}" viewBox="0 0 16 16" aria-hidden="true">${GLYPHS[name]}</svg>`;

// The system spinner: eight spokes, the lead one darkest.
const SPINNER = `<svg class="spinner" viewBox="0 0 16 16" aria-hidden="true">${
  Array.from({ length: 8 }, (_, i) => `<path d="M8 1.6v3" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity="${(1 - i * 0.11).toFixed(2)}" transform="rotate(${-i * 45} 8 8)"/>`).join("")
}</svg>`;

// Sunday's mark: a sun, a solid circle with eight short rounded rays.
const SUN = `<svg class="sun" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="3.3" fill="currentColor"/><g stroke="currentColor" stroke-width="1.5" stroke-linecap="round">${
  Array.from({ length: 8 }, (_, i) => `<path d="M8 1.3v1.6" transform="rotate(${i * 45} 8 8)"/>`).join("")
}</g></svg>`;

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

function lasted(ms) {
  const s = Math.floor(Math.max(0, ms) / 1000);
  const hh = Math.floor(s / 3600), mm = Math.floor(s / 60) % 60;
  return (hh ? `${hh}:${pad2(mm)}` : String(mm)) + ":" + pad2(s % 60);
}

function keyCaps(doc, keys, text) {
  const hint = make(doc, "span", "hint");
  for (const k of keys) hint.append(make(doc, "span", "key", k));
  hint.append(make(doc, "span", null, text));
  return hint;
}

// The status pill: the voice state in words, with a dot, level bars, a spinner or a glyph.
function makePill(doc) {
  const el = make(doc, "span", "pill tone-neutral look-dot");
  el.innerHTML = `<span class="ind"><i class="dot"></i><span class="bars"><i></i><i></i><i></i><i></i></span>`
    + `${SPINNER}${glyph("micoff")}${glyph("alert")}</span>`;
  const label = make(doc, "span", "pill-label");
  el.append(label);
  return {
    el,
    set(view) {
      const cls = `pill tone-${view.tone} look-${view.look}`;
      if (el.className !== cls) el.className = cls;
      setText(label, view.label);
    },
  };
}

// ---------------------------------------------------------------- the panels

// Each panel is a window of its own, opened blank from this page and written into from here.
// Its height follows its content; this page measures it and tells the app where it goes.
const panels = new Map();
const loadMark = Date.now().toString(36);

function openPanel(name, cls) {
  const w = window.open("", `${name}@${loadMark}`);
  if (!w) return null;
  const d = w.document;
  d.open();
  d.write(`<!doctype html><html><head><meta charset="utf-8"><base href="${document.baseURI}">`
    + `<link rel="stylesheet" href="deck.css"><title>Sunday</title></head>`
    + `<body class="panel ${cls}${isMac ? "" : " win"}"><div class="rim"></div><div class="root"></div></body></html>`);
  d.close();
  const p = { name, w, d, root: d.querySelector(".root"), placed: undefined };
  new w.ResizeObserver(relayout).observe(p.root);
  d.fonts.ready.then(relayout);
  panels.set(name, p);
  return p;
}

function iconButton(doc, name, title, onClick) {
  const b = make(doc, "button", "icon-button");
  b.type = "button";
  b.title = title;
  b.setAttribute("aria-label", title);
  b.innerHTML = icon(name);
  b.addEventListener("click", onClick);
  return b;
}

// ---- the caption: the live exchange, bottom centre

const caption = openPanel("caption", "caption");
const capTop = make(caption.d, "div", "top");
const capPill = makePill(caption.d);
const capMeta = make(caption.d, "span", "meta");
capTop.append(capPill.el, capMeta);
const capAsked = make(caption.d, "div", "asked");
const capSaid = make(caption.d, "div", "said");
const capSteps = make(caption.d, "div", "steps");
caption.root.append(capTop, capAsked, capSaid, capSteps);

// ---- the work in progress: a small card for each task, over the caption

const CHIPS = 4;
const chips = [];
for (let i = 0; i < CHIPS; i++) {
  const p = openPanel(`task${i}`, "taskchip");
  const top = make(p.d, "div", "head");
  const sub = make(p.d, "div", "sub");
  p.$ = { what: make(p.d, "span", "what"), elapsed: make(p.d, "span", "elapsed"), detail: make(p.d, "span", "detail") };
  top.append(make(p.d, "span", "dot"), p.$.what);
  sub.append(p.$.detail, p.$.elapsed);
  p.root.append(top, sub, make(p.d, "div", "track"));
  p.task = null;
  chips.push(p);
}

// ---- the status capsule: Sunday, the microphone, the work running and the devices connected

const status = openPanel("status", "status-capsule hug");
const brand = make(status.d, "div", "brand");
brand.innerHTML = SUN;
brand.append(make(status.d, "span", null, "Sunday"));
status.root.append(brand);
const statusItems = {};
for (const key of ["mic", "tasks"]) {
  const seg = make(status.d, "div", "seg");
  const item = make(status.d, "div", "item");
  const mark = make(status.d, "span", "mark");
  const text = make(status.d, "span", "label");
  item.append(mark, text);
  seg.append(item);
  status.root.append(seg);
  statusItems[key] = { item, mark, text, look: "" };
}
const devicesEl = make(status.d, "div", "seg devices");
status.root.append(devicesEl);

// ---- the controls, down the right edge

const dock = openPanel("dock", "dock hug");
const dockButtons = {};
function dockButton(key, iconName, label, title, onClick) {
  const b = make(dock.d, "button", "dock-button");
  b.type = "button";
  b.title = title;
  b.innerHTML = icon(iconName);
  const text = make(dock.d, "span", "label", label);
  b.append(text);
  b.addEventListener("click", () => { if (!b.disabled) onClick(); });
  dock.root.append(b);
  dockButtons[key] = { b, text };
}
const dockSep = () => dock.root.append(make(dock.d, "div", "sep"));
dockButton("mute", "mic", "Mute", "Mute the microphone", () => send({ type: muted ? "unmute" : "mute" }));
dockButton("voice", "voice", "Voice", "ElevenLabs voice", toggleVoice);
dockSep();
dockButton("details", "details", "Details", "Show the details", toggleDetails);
dockButton("focus", "focus", "Focus", `Focus mode (${keyText(KEYS.mode)})`, () => setMode("focus"));
dockButton("pass", "pointer", "Clicks", "Pass clicks through", () => setPass(!ui.pass));
dockSep();
dockButton("settings", "sliders", "Settings", "Settings", () => api.settingsMenu());

// ---- the head: the live exchange as a compact bar, over the details, as the focus bar, or at
// the top of the screen while the overlay is off

const head = openPanel("head", "minibar");
const headText = make(head.d, "div", "text");
const headLine = make(head.d, "div", "line");
const headPill = makePill(head.d);
const headAsked = make(head.d, "span", "asked");
const headTime = make(head.d, "span", "meta");
headLine.append(headPill.el, headAsked, headTime);
const headSaid = make(head.d, "div", "said");
headText.append(headLine, headSaid);
// Its level bars move by themselves (deck.css), since the deck page is hidden while the overlay is off.
const headBack = iconButton(head.d, "deck", "Open the deck", () => setMode("deck"));
head.root.append(headText, headBack);

// ---- toasts, in focus mode

const toastPanel = openPanel("toasts", "toasts");
const toasts = [];

// ---- the earlier answers and the shortcuts, bottom left

const recentPanel = openPanel("recent", "recent");
const recentList = make(recentPanel.d, "div", "section");
recentList.hidden = true;
const shortcuts = make(recentPanel.d, "div", "section");
shortcuts.append(make(recentPanel.d, "div", "section-title", "Shortcuts"),
  keyCaps(recentPanel.d, KEYS.show, "Show or hide"), keyCaps(recentPanel.d, KEYS.mode, "Deck or focus"));
recentPanel.root.append(recentList, shortcuts);

// ---------------------------------------------------------------- moving panels

// On the deck the status capsule and the controls can be dragged by their card between the
// buttons. Where they end up is kept per screen size; Reset Panel Layout in Settings puts them back.
const MOVABLE = new Set(["status", "dock"]);
const HUG = new Set(["status", "dock"]);      // as wide as their content
const screenKey = () => `o:${window.innerWidth}x${window.innerHeight}`;

function rectOf(p) {
  const [x, y, width, height] = String(p.placed || "").split(",").map(Number);
  return Number.isFinite(height) ? { x, y, width, height } : null;
}

function gestureFrom(p, el) {
  el.addEventListener("pointerdown", (e) => {
    const r = rectOf(p);
    if (e.target.closest("button") || !r || e.button !== 0 || ui.mode !== "deck") return;
    e.preventDefault();
    el.setPointerCapture(e.pointerId);
    const key = screenKey();
    const sx = e.screenX, sy = e.screenY;
    const move = (ev) => {
      const L = (layouts[key] ||= {});
      L[p.name] = { x: r.x + ev.screenX - sx, y: r.y + ev.screenY - sy };
      layout();
    };
    const end = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", end);
      el.removeEventListener("pointercancel", end);
      saveUi();
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", end);
    el.addEventListener("pointercancel", end);
  });
}

for (const p of panels.values()) {
  if (!MOVABLE.has(p.name)) continue;
  p.root.classList.add("handle");
  gestureFrom(p, p.root);
}

function resetLayout() {
  delete layouts[screenKey()];
  saveUi();
  layout();
}
api.onResetLayout(resetLayout);

// ---------------------------------------------------------------- the deck's own drawing

const focusHint = $("focusHint");
focusHint.append(keyCaps(document, KEYS.mode, "Brings the deck back"));

// The devices the brain has connected, in the status capsule: each ear by its computer, each cube
// as a speaker, orange while its mute button is on.
const EARS = { mac: "Mac", pc: "PC", windows: "PC" };
let devicesKey = "";
function renderDevices() {
  const list = [];
  if (devices) {
    const ears = Array.isArray(devices.ears) ? devices.ears : Object.keys(devices.ears || {});
    for (const e of ears) list.push([EARS[String(e).toLowerCase()] || String(e).replace(/^\w/, (c) => c.toUpperCase()), "success"]);
    const cubes = Array.isArray(devices.cubes) ? devices.cubes : [];
    cubes.forEach((c, i) => list.push([cubes.length > 1 ? `Speaker ${i + 1}` : "Speaker", devices.hw_muted?.includes(c) ? "warning" : "success"]));
  }
  const key = JSON.stringify(list);
  if (key === devicesKey) return;
  devicesKey = key;
  const d = status.d;
  devicesEl.replaceChildren(...list.map(([name, tone]) => {
    const item = make(d, "div", `item tone-${tone}`);
    item.title = tone === "warning" ? `${name}: its mute button is on` : `${name}: connected`;
    item.append(make(d, "span", "dot"), make(d, "span", null, name));
    return item;
  }));
}

// The last few answers, fading as they age, at the bottom left. What the caption is showing is
// left out until it has gone quiet.
let recentKey = "";
function renderRecent() {
  const showing = live.kind === "idle" ? null : live.card;
  const done = [...cards.values()]
    .filter((c) => c.finished && !c.audible && c.reply && !c.filler && c !== showing)
    .sort((a, b) => b.at - a.at).slice(0, 3);
  const key = done.map((c) => `${c.id}:${c.reply}`).join("|");
  if (key === recentKey) return;
  recentKey = key;
  const d = recentPanel.d;
  recentList.replaceChildren();
  recentList.hidden = !done.length;
  if (!done.length) return;
  recentList.append(make(d, "div", "section-title", "Earlier"));
  for (const c of done) {
    const row = make(d, "div", "row");
    const text = make(d, "span", "text", c.reply);
    text.title = c.reply;
    row.append(make(d, "span", "meta", timeOf(c.at)), text);
    recentList.append(row);
  }
}

// ---------------------------------------------------------------- mode, pass clicks and layout

let ui = { mode: "deck", pass: false };
let focusHintTimer = null;
// The panels he has moved, per screen size: { "o:WxH": { name: { x, y } } }.
let layouts = {};
const saveUi = () => api.ui({ ...ui, layouts });

function setMode(mode) {
  if (mode !== "deck" && mode !== "focus") return;
  const was = ui.mode;
  ui.mode = mode;
  saveUi();
  document.body.classList.toggle("focus", mode === "focus");
  clearTimeout(focusHintTimer);
  focusHint.classList.toggle("on", mode === "focus" && was !== "focus");
  if (mode === "focus") focusHintTimer = setTimeout(() => { focusHint.classList.remove("on"); }, 6000);
  render();
}

function setPass(on) {
  ui.pass = !!on;
  saveUi();
  api.pass(ui.pass);
  render();
}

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
  p.placed = key;
  api.place(p.name, rect ? { x: Math.round(rect.x), y: Math.round(rect.y), width: Math.round(rect.width), height: Math.round(rect.height) } : null);
}

const CAPTION_W = 680;      // the caption, at most
const RECENT_W = 280;       // the earlier answers and the shortcuts
const DETAILS_W = 860;      // the details sheet and the bar over it, at most
const HEAD_W = 640;         // the focus bar
const TOAST_W = 340;
const CHIPS_PER_ROW = 3;

// Where everything goes, in the deck's own coordinates. On the deck the caption sits at the
// bottom centre with the work in progress over it in rows of three, as wide as the caption; the
// status capsule keeps the top left, the controls the right edge and the earlier answers the
// bottom left, and the middle column between them is where the details come up, under the bar.
let lastDetails = "";
function layout() {
  const W = window.innerWidth, H = window.innerHeight;
  if (!W || !H) return;
  const m = W < 1700 ? 24 : 32, gap = 12;
  const at = {};
  let details;

  if (ui.mode === "deck" && overlayOn) {
    const L = layouts[screenKey()] || {};
    const open = detailsOpen();
    const st = measure(status, null);
    at.status = { x: m, y: m, width: st.width, height: st.height };
    const ds = measure(dock, null);
    at.dock = { x: W - m - ds.width, y: Math.round((H - ds.height) / 2), width: ds.width, height: ds.height };
    // Where he has put a panel wins over where it would go, kept inside the screen.
    for (const name of MOVABLE) {
      const r = at[name], saved = L[name];
      if (!r || !saved) continue;
      at[name] = {
        x: Math.max(0, Math.min(W - r.width, saved.x ?? r.x)),
        y: Math.max(0, Math.min(H - r.height, saved.y ?? r.y)),
        width: r.width, height: r.height,
      };
    }
    const rw = Math.min(RECENT_W, Math.round(W * 0.2));
    const rh = measure(recentPanel, rw).height;
    at.recent = { x: m, y: H - m - rh, width: rw, height: rh };
    // The middle column: clear of the earlier answers and the controls, under the capsule's row.
    const side = m + Math.max(rw, ds.width) + 2 * gap;
    const colW = Math.max(360, W - 2 * side);
    const top = m + st.height + gap;
    if (!open) {
      const capW = Math.min(CAPTION_W, colW);
      const capH = measure(caption, capW).height;
      const capX = Math.round((W - capW) / 2), capY = H - m - capH;
      at.caption = { x: capX, y: capY, width: capW, height: capH };
      const cw = Math.floor((capW - (CHIPS_PER_ROW - 1) * gap) / CHIPS_PER_ROW);
      chips.filter((p) => p.task).forEach((p, i) => {
        const size = measure(p, cw);
        const row = Math.floor(i / CHIPS_PER_ROW), col = i % CHIPS_PER_ROW;
        at[p.name] = { x: capX + col * (cw + gap), y: capY - (row + 1) * (size.height + gap), width: cw, height: size.height };
      });
    }
    const dw = Math.min(DETAILS_W, colW), dx = Math.round((W - dw) / 2);
    const headH = measure(head, dw).height;
    if (open) at.head = { x: dx, y: top, width: dw, height: headH };
    const dy = top + headH + gap;
    details = { x: dx, y: dy, width: dw, height: H - m - dy };
    at.toasts = null;
  } else {
    // One width whatever it says, so it holds still while his words and the answer come in.
    const top = 16;
    const hw = Math.min(HEAD_W, W - 2 * m);
    const hs = measure(head, hw);
    const headOn = headWanted();
    if (headOn) at.head = { x: Math.round((W - hw) / 2), y: top, width: hw, height: hs.height };
    const ts = measure(toastPanel, TOAST_W);
    at.toasts = toasts.length ? { x: W - m - TOAST_W, y: top, width: TOAST_W, height: ts.height } : null;
    const dw = Math.min(DETAILS_W, W - 64);
    const dy = headOn ? top + hs.height + gap : 40;
    details = { x: Math.round((W - dw) / 2), y: dy, width: dw, height: H - 32 - dy };
    focusHint.style.top = `${headOn ? top + hs.height + 10 : 24}px`;
  }

  for (const p of panels.values()) {
    const rect = at[p.name];
    if (rect && !HUG.has(p.name)) p.root.style.width = `${rect.width}px`;
    place(p, rect || null);
  }
  const key = JSON.stringify(details);
  if (key !== lastDetails) { lastDetails = key; api.detailsRect(details); }
}

window.addEventListener("resize", relayout);

// ---------------------------------------------------------------- the exchange cards

// Every query gets its own card, keyed by the id the server puts on each event about it. A card
// holds one state at a time (Listening, Thinking, Answering...), his words as they were heard,
// one plain line of what is being done while it works, and the answer. The caption follows the
// newest; the answers before it are the earlier ones at the bottom left.
const STATES = {
  listening: ["Listening", "listening"],
  thinking: ["Thinking", "thinking"],
  speaking: ["Speaking", "speaking"],
  answered: ["Answered", "answered"],
  announcing: ["Announcement", "speaking"],
  announced: ["Announcement", "answered"],
  late: ["Follow-up", "speaking"],
  lateDone: ["Follow-up", "answered"],
  idle: ["Sunday", "quiet"],
  stopped: ["Stopped", "quiet"],
  skipped: ["Skipped", "quiet"],
  closed: ["Closed", "quiet"],
  error: ["Couldn\u2019t answer", "alert"],
};

const cards = new Map();            // id -> card, oldest first
let current = null;                 // the card the middle of the deck follows
let lastId = null;                  // for events from a server that sends no id
let seq = 0;

function makeCard(id, kind = "question") {
  const card = {
    id, kind, state: "idle", look: "quiet", label: "Sunday", finished: false, audible: false, endState: "idle",
    at: Date.now(), touched: Date.now(), doneAt: 0, you: "", partial: false, earlier: false,
    status: "", statusWant: "", statusAt: 0, statusTimer: null, steps: [], reply: "", filler: false,
    note: "", ear: false, heard: false,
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

function follow(card) {
  current = card;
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

// ---------------------------------------------------------------- what is live right now

let live = { kind: "idle" };
let lingerTimer = null;
let overlayOn = true;

function liveState() {
  if (!connected && unreachableSaid) return { kind: "offline" };
  if (muted) return { kind: "muted" };
  const c = current;
  if (!c) return { kind: "idle" };
  if (!c.finished) {
    const kind = c.look === "thinking" ? "thinking" : c.look === "speaking" ? "speaking"
      : c.look === "listening" ? "listening" : c.reply ? "speaking" : "listening";
    return { kind, card: c };
  }
  if (c.audible) return { kind: "speaking", card: c };
  const linger = ui.mode === "deck" && overlayOn ? ANSWER_LINGER_MS : FOCUS_LINGER_MS;
  const left = c.doneAt + linger - Date.now();
  if (left > 0 && (c.look === "answered" || c.look === "alert")) {
    clearTimeout(lingerTimer);
    lingerTimer = setTimeout(render, left + 30);
    return { kind: c.look === "alert" ? "error" : "answered", card: c };
  }
  return { kind: "idle", card: c };
}

// In focus mode the head is a strip that never goes away: his words as they are heard, and
// between questions the last thing he said.
function headWanted() {
  if (!overlayOn) return stripWanted();
  if (ui.mode === "deck") return detailsOpen();
  return true;
}

// The overlay is off: the bar shows only for an exchange he started, never for an announcement.
const EXCHANGE = new Set(["listening", "thinking", "speaking", "answered", "error"]);
function stripWanted() {
  return EXCHANGE.has(live.kind) && !!live.card && live.card.kind !== "announce" && live.card.kind !== "late";
}

function lastHeard() {
  let last = null;
  for (const c of cards.values()) if (c.you && c.kind !== "announce" && (!last || c.at >= last.at)) last = c;
  return last;
}

const QUIET = {
  idle: "Say “Sunday” to ask anything.",
  muted: "Sunday listens only for “unmute” until you turn the microphone back on.",
  offline: "Reconnecting…",
};

// What the caption and the head both show: the state as a pill (its words, its colour and its
// mark), the question and the line.
function describe(state) {
  const c = state.card;
  switch (state.kind) {
    case "listening":
      return { label: "Listening", tone: "accent", look: "bars", asked: "", said: c.you, partial: c.partial };
    case "thinking":
      return { label: "Thinking", tone: "neutral", look: "spinner", asked: "", said: c.you, steps: c.steps.slice(-3) };
    case "speaking":
      return { label: c.label === "Sunday" ? "Speaking" : c.label, tone: "accent", look: "bars", asked: c.you, said: c.reply || c.you };
    case "answered":
      return { label: c.label, tone: "neutral", look: "dot", asked: c.you, said: c.reply };
    case "error":
      return { label: "Couldn’t answer", tone: "danger", look: "alert", asked: c.you, said: c.note, quiet: true };
    case "muted":
      return { label: "Mic off", tone: "neutral", look: "micoff", said: QUIET.muted, quiet: true };
    case "offline":
      return { label: "Can’t reach Sunday", tone: "danger", look: "alert", said: QUIET.offline, quiet: true };
    default:
      return { label: "Ready", tone: "neutral", look: "dot", said: QUIET.idle, quiet: true };
  }
}

function saidSize(view) {
  const len = (view.said || "").length;
  return view.quiet ? "14px" : len <= 140 ? "19px" : len <= 300 ? "18px" : "17px";
}

function renderLive() {
  live = liveState();
  const view = describe(live);
  capPill.set(view);
  setText(capAsked, view.asked || "");
  setText(capMeta, live.card && !view.quiet ? (live.card.ear ? (isMac ? "This Mac · " : "Mac · ") : "") + timeOf(live.card.at) : "");
  setText(capSaid, view.said || "");
  capSaid.classList.toggle("quiet", !!view.quiet);
  capSaid.classList.toggle("tail", !!view.partial);
  capSaid.style.setProperty("--said-size", saidSize(view));
  capSteps.replaceChildren();
  (view.steps || []).forEach((step, i, all) => {
    const chip = make(caption.d, "span", `step-chip ${i === all.length - 1 ? "tone-accent" : "tone-success"}`);
    chip.append(make(caption.d, "span", "dot"), make(caption.d, "span", null, step));
    capSteps.append(chip);
  });

  // The head: the same, smaller.
  const compactIdle = ui.mode === "deck" && live.kind === "idle" && current && current.reply;
  const heard = ui.mode === "focus" && live.kind === "idle" ? lastHeard() : null;
  if (heard) {
    headPill.set(view);
    setText(headAsked, "You said");
    headAsked.className = "asked plain";
    setText(headSaid, `“${heard.you}”`);
    setText(headTime, timeOf(heard.at));
  } else if (compactIdle) {
    headPill.set({ label: current.label === "Sunday" ? "Ready" : current.label, tone: "neutral", look: "dot" });
    setText(headAsked, current.you || "");
    headAsked.className = "asked";
    setText(headSaid, current.reply);
    setText(headTime, timeOf(current.at));
  } else {
    headPill.set(view);
    // While it works, the step it is on stands where the question goes.
    const step = view.steps?.length ? view.steps[view.steps.length - 1] : "";
    setText(headAsked, step || view.asked || "");
    headAsked.className = step ? "asked step" : "asked";
    setText(headSaid, view.said || "");
    setText(headTime, live.card && !view.quiet ? timeOf(live.card.at) : "");
  }
  headSaid.classList.toggle("quiet", !!view.quiet && !compactIdle && !heard);
  headSaid.classList.toggle("tail", !!view.partial && !heard);
  headBack.hidden = ui.mode !== "focus";
}

// ---------------------------------------------------------------- the status capsule and the controls

function renderStatus() {
  let mic;
  if (!connected && unreachableSaid) mic = ["danger", "alert", "Can’t reach Sunday"];
  else if (muted) mic = ["neutral", "micoff", "Mic off"];
  else if (devices && Array.isArray(devices.cubes) && !devices.cubes.length) mic = ["warning", "dot", "Speaker offline"];
  else if (devices?.hw_muted?.length) mic = ["warning", "dot", "Speaker mic off"];
  else mic = ["success", "dot", "Mic live"];
  setItem(statusItems.mic, ...mic);

  const running = visibleTasks().filter((t) => !t.ended).length;
  if (running) setItem(statusItems.tasks, "accent", "dot", `${plural(running, "task", "tasks")} running`);
  else statusItems.tasks.item.hidden = true;
}

function setItem(it, tone, look, text) {
  it.item.hidden = false;
  it.item.className = `item tone-${tone}${tone === "danger" ? " t-danger" : ""}`;
  if (it.look !== look) {
    it.look = look;
    it.mark.className = look === "dot" ? "dot" : "mark";
    it.mark.innerHTML = look === "dot" ? "" : glyph(look);
  }
  setText(it.text, text);
}

function renderDock() {
  const m = dockButtons.mute;
  m.b.disabled = !connected;
  m.b.classList.toggle("alert", muted);
  m.b.title = muted ? "Turn the microphone back on" : "Mute the microphone";
  const want = muted ? "micOff" : "mic";
  if (m.icon !== want) { m.icon = want; m.b.querySelector("svg").outerHTML = icon(want); }
  setText(m.text, muted ? "Unmute" : "Mute");
  const v = dockButtons.voice;
  v.b.disabled = !connected || elevenlabs == null;
  v.b.classList.toggle("on", !!elevenlabs);
  v.b.title = elevenlabs ? "ElevenLabs voice is on" : "ElevenLabs voice";
  const dt = dockButtons.details;
  dt.b.disabled = !detailsOpen() && !lastShownId;
  dt.b.classList.toggle("on", detailsOpen());
  dt.b.title = detailsOpen() ? "Hide the details" : "Show the details";
  const p = dockButtons.pass;
  p.b.classList.toggle("on", ui.pass);
  p.b.title = ui.pass ? "Stop passing clicks through" : "Pass clicks through";
}

function render() {
  renderLive();
  renderStatus();
  renderDock();
  renderDevices();
  renderRecent();
  relayout();
}


// ---------------------------------------------------------------- work in progress

const tasks = new Map();            // id -> { id, label, status, started, ended }

function visibleTasks() {
  // A question's own lookup is already on its card, so it is not listed again here.
  return [...tasks.values()].filter((t) => !(t.id.startsWith("q-") && cards.has(t.id.slice(2))));
}

function startTask(e) {
  if (tasks.has(e.id)) { updateTask(e); return; }
  tasks.set(e.id, { id: e.id, label: e.label || e.kind || "Working", status: e.status || "", started: Date.now(), ended: 0 });
  renderWork();
}

function updateTask(e) {
  const t = tasks.get(e.id);
  if (t && e.status && t.status !== e.status) { t.status = e.status; renderWork(); }
}

function endTask(id) {
  const t = tasks.get(id);
  if (!t || t.ended) return;
  t.ended = Date.now();
  renderWork();
  if (ui.mode === "focus" && !id.startsWith("q-")) toast({ tone: "success", label: "Done", text: t.label, detail: t.status });
  setTimeout(() => { tasks.delete(id); renderWork(); }, TASK_DONE_MS);
}

// The first few take the cards over the caption; the status capsule counts them all.
function renderWork() {
  const list = visibleTasks();
  chips.forEach((p, i) => {
    const t = list[i] || null;
    p.task = t;
    if (!t) return;
    p.root.className = `root${t.ended ? " done" : ""}`;
    setText(p.$.what, t.label);
    p.$.what.title = t.label;
    setText(p.$.elapsed, t.ended ? "Done" : lasted(Date.now() - t.started));
    setText(p.$.detail, t.status && t.status !== t.label ? t.status : "");
  });
  render();
}

function tickTasks() {
  for (const p of chips) if (p.task && !p.task.ended) setText(p.$.elapsed, lasted(Date.now() - p.task.started));
}

// ---------------------------------------------------------------- toasts

function toast(t) {
  const item = { ...t, at: Date.now() };
  toasts.unshift(item);
  if (toasts.length > 3) toasts.length = 3;
  renderToasts();
  setTimeout(() => {
    const i = toasts.indexOf(item);
    if (i >= 0) { toasts.splice(i, 1); renderToasts(); }
  }, TOAST_MS);
}

function renderToasts() {
  const d = toastPanel.d;
  toastPanel.root.replaceChildren(...toasts.map((t) => {
    const el = make(d, "div", `toast tone-${t.tone}`);
    const top = make(d, "div", "head");
    top.append(make(d, "span", "dot"), make(d, "span", "label", t.label), make(d, "span", "meta", timeOf(t.at)));
    el.append(top, make(d, "div", "text", t.text));
    if (t.detail) el.append(make(d, "div", "detail", t.detail));
    return el;
  }));
  relayout();
}

// ---------------------------------------------------------------- the details sheet

let canvasOpenId = null;            // the details up on screen
let lastShownId = null;             // the last details shown, which Show Details brings back
const detailsOpen = () => canvasOpenId != null;

function onCanvas(e) {
  api.canvas(e, null);
}

function reopenDetails(id) {
  api.canvasReopen(id, null);
  send({ type: "canvas_state", id, machine, shown: true, reopened: true });
}

function toggleDetails() {
  if (canvasOpenId) api.detailsClose();
  else if (lastShownId) reopenDetails(lastShownId);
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

// ---------------------------------------------------------------- muting, the voice, the devices

let muted = false;
let elevenlabs = null;              // unknown until the server says
let devices = null;                 // the devices the brain has connected, from "hello" and every "sync"

function setMuted(on) {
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
  if (e.devices) devices = e.devices;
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
// The deck's part of opening and closing (main.js): as the panels' windows fade up their cards
// settle into place, and as they fade away the cards drop back a little.
api.onOverlayAnim((step) => {
  if (step === "sink") document.body.classList.add("away");
  else if (step === "rise") document.body.classList.remove("away");
  sinkPanels();
});

// The deck stays sunk while the overlay is off, but the head shows then as the small bar, so it
// sinks only with the overlay.
function sinkPanels() {
  const away = document.body.classList.contains("away");
  for (const p of panels.values()) p.d.body.classList.toggle("away", away && (overlayOn || p !== head));
}

api.onOverlayState((state) => {
  overlay = state;
  reportOverlay();
  if (!!state.shown === overlayOn) return;
  overlayOn = !!state.shown;
  sinkPanels();
  // The switch hides or shows every panel itself, so each one is placed afresh.
  for (const p of panels.values()) p.placed = null;
  render();
});
api.onNotice((text) => { if (ui.mode === "focus") toast({ tone: "accent", label: "Sunday", text }); });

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

api.onToggleMode((to) => setMode(to || (ui.mode === "deck" ? "focus" : "deck")));

(async () => {
  const saved = await api.uiState();
  ui = { mode: saved?.mode === "focus" ? "focus" : "deck", pass: !!saved?.pass };
  // Only places kept for this layout; ones from an earlier layout no longer mean anything.
  const kept = saved?.layouts && typeof saved.layouts === "object" ? saved.layouts : {};
  layouts = Object.fromEntries(Object.entries(kept).filter(([k]) => k.startsWith("o:")));
  document.body.classList.toggle("focus", ui.mode === "focus");
  api.pass(ui.pass);
  setInterval(tickTasks, 1000);
  renderWork();
  render();
  connect();
})();
