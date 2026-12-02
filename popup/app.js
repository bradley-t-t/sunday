"use strict";
// Sunday on a computer. This page is the popup that opens from Sunday's mark in the Mac's menu bar
// and the Windows notification area: Home (the exchange now, what Sunday is looking into on its
// own, the switches, the conversations that matter, the work in progress, the last few answers and
// a field to ask in words), Conversations, Routines, Operations (background jobs) and Truck as tabs,
// and the dialogue, the settings and the details of an answer pushed over them. The words on screen
// stay general on purpose: the Pi is the Core, Claude sessions are conversations, computers are this
// computer, the laptop or the desktop, and no service or model is ever named. It owns the connection
// to Sunday and keeps running while the popup is hidden, so the mark and the live caption by it
// always know what Sunday is doing. main.js and menubar.js place the windows; this page asks them.

const api = window.sunday;
const $ = (id) => document.getElementById(id);

const MAX_CARDS = 60;
const STATUS_MIN_MS = 700;          // a status line stays this long before the next replaces it
const ANSWER_LINGER_MS = 45000;     // an answer stays on Home's "now" this long
const CAPTION_LINGER_MS = 9000;     // and in the live caption by the mark this long
const TASK_DONE_MS = 4000;
const SETTLE_MS = 3000;
const LOST_AFTER_MS = 20000;
const SILENT_AFTER_MS = 35000;
const UNREACHABLE_AFTER_MS = 4000;
const JOBS_EVERY_MS = 10000;
const TRUCK_FRESH_MS = 60000;

// ---------------------------------------------------------------- drawing helpers

// Line icons on a 24-point grid.
const ICONS = {
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
  micOff: '<path d="M15 9.5V6a3 3 0 0 0-5.6-1.5M9 9v2a3 3 0 0 0 4.7 2.5M5.5 11a6.5 6.5 0 0 0 10.4 5.2M18.5 11a6.4 6.4 0 0 1-.6 2.7M12 17.5V21M8.5 21h7M4 4l16 16"/>',
  voice: '<path d="M4 10.5v3M8 7.5v9M12 4.5v15M16 8.5v7M20 10.5v3"/>',
  laptop: '<rect x="4.5" y="5" width="15" height="10.5" rx="1.6"/><path d="M2.5 19h19"/>',
  stop: '<rect x="6.5" y="6.5" width="11" height="11" rx="2.2"/>',
  truck: '<path d="M2.5 7.5h11v8.5h-11zM13.5 10.5h4l3 3.2v2.3h-7"/><circle cx="6.5" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>',
  activity: '<path d="M3 12h4l2.5-6 5 12 2.5-6H21"/>',
  gear: '<path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h7M15 17h5"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="13" cy="17" r="2"/>',
  power: '<path d="M12 3.5v8"/><path d="M7.1 6.6a7 7 0 1 0 9.8 0"/>',
  expand: '<path d="M14 4h6v6M10 20H4v-6M20 4l-6.5 6.5M4 20l6.5-6.5"/>',
  collapse: '<path d="M14.5 4.5v5h5M9.5 19.5v-5h-5M14.5 9.5l5.5-5.5M9.5 14.5L4 20"/>',
  close: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
  home: '<path d="M4 10.5L12 4l8 6.5V19a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19z"/><path d="M9.5 20.5v-6h5v6"/>',
  doc: '<path d="M7 3.5h7l4.5 4.5v11a1.5 1.5 0 0 1-1.5 1.5H7A1.5 1.5 0 0 1 5.5 19V5A1.5 1.5 0 0 1 7 3.5z"/><path d="M13.5 3.5V8.5h5M9 12.5h6M9 16h4"/>',
  send: '<path d="M12 19V5M6 11l6-6 6 6"/>',
  refresh: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4"/>',
  repeat: '<path d="M4.5 11V9.5A3 3 0 0 1 7.5 6.5h11M15.5 3.5l3 3-3 3M19.5 13v1.5a3 3 0 0 1-3 3h-11M8.5 20.5l-3-3 3-3"/>',
  lock: '<rect x="5.5" y="10.5" width="13" height="10" rx="2"/><path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 7 0v3"/>',
  unlock: '<rect x="5.5" y="10.5" width="13" height="10" rx="2"/><path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 6.8-1.2"/>',
  engine: '<path d="M12 3.5v8"/><path d="M7.1 6.6a7 7 0 1 0 9.8 0"/>',
  horn: '<path d="M4 10v4h3l6 4V6L7 10z"/><path d="M16.5 9a4 4 0 0 1 0 6M19 6.5a7.5 7.5 0 0 1 0 11"/>',
  check: '<path d="M5.5 12.5l4.2 4.2 8.8-9.4"/>',
  alert: '<path d="M12 4l9 16H3z"/><path d="M12 10v4.5M12 17.4v.1"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  skip: '<path d="M6 6l8 6-8 6zM17.5 6v12"/>',
  play: '<path d="M8 5.5l11 6.5-11 6.5z"/>',
  chev: '<path d="M9.5 6l6 6-6 6"/>',
  open: '<path d="M9 5h10v10M19 5L6 18"/>',
  back: '<path d="M14.5 6l-6 6 6 6"/>',
  sky: '<path d="M7 18h9.5a3.5 3.5 0 0 0 .4-7A5 5 0 0 0 7.3 10.1 4 4 0 0 0 7 18Z"/>',
  day: '<rect x="4" y="5.5" width="16" height="14.5" rx="3"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>',
  sites: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.6 2.6 3.6 5.4 3.6 8.5s-1 5.9-3.6 8.5c-2.6-2.6-3.6-5.4-3.6-8.5s1-5.9 3.6-8.5Z"/>',
  mail: '<rect x="3.5" y="6" width="17" height="12.5" rx="2.5"/><path d="m4.5 7.5 7.5 6 7.5-6"/>',
  core: '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7.5"/>',
  rest: '<path d="M19 14.5A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.5Z"/>',
  plus: '<path d="M12 6.5v11M6.5 12h11"/>',
  search: '<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>',
  minus: '<path d="M6.5 12h11"/>',
  chat: '<path d="M5 5.5h14a1.5 1.5 0 0 1 1.5 1.5v8.5A1.5 1.5 0 0 1 19 17h-8.5L6 20.5V17H5a1.5 1.5 0 0 1-1.5-1.5V7A1.5 1.5 0 0 1 5 5.5z"/><path d="M8 10h8M8 13h5"/>',
};
const icon = (name, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`;

// Sunday's mark: a solid sun with eight short rounded rays.
const SUN = `<svg class="sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.6" fill="currentColor"/><g stroke="currentColor" stroke-width="2" stroke-linecap="round">${
  Array.from({ length: 8 }, (_, i) => `<path d="M12 2.4v2.2" transform="rotate(${i * 45} 12 12)"/>`).join("")
}</g></svg>`;

const SPINNER = `<svg class="spinner" viewBox="0 0 16 16" aria-hidden="true">${
  Array.from({ length: 8 }, (_, i) => `<path d="M8 1.6v3" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" opacity="${(1 - i * 0.11).toFixed(2)}" transform="rotate(${-i * 45} 8 8)"/>`).join("")
}</svg>`;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function setText(node, text) {
  text = text ?? "";
  if (node.textContent !== text) node.textContent = text;
}

const pad2 = (n) => String(n).padStart(2, "0");
const timeOf = (ms) => new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const dayOf = (ms) => new Date(ms).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

function lasted(ms) {
  const s = Math.floor(Math.max(0, ms) / 1000);
  const hh = Math.floor(s / 3600), mm = Math.floor(s / 60) % 60;
  return (hh ? `${hh}:${pad2(mm)}` : String(mm)) + ":" + pad2(s % 60);
}

function ago(ms) {
  const s = Math.round((Date.now() - ms) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} hr ago`;
  return dayOf(ms);
}

// A time from the Pi: seconds or milliseconds since 1970, or an ISO string.
function toMs(v) {
  if (v == null || v === "") return null;
  if (typeof v === "number") return v > 1e12 ? v : v * 1000;
  const n = Number(v);
  if (Number.isFinite(n)) return n > 1e12 ? n : n * 1000;
  const t = Date.parse(v);
  return Number.isFinite(t) ? t : null;
}

function pillHTML() {
  return `<span class="ind"><i class="dot"></i><span class="bars"><i></i><i></i><i></i><i></i></span>${SPINNER}`
    + `<svg class="glyph i sm" viewBox="0 0 24 24" aria-hidden="true"></svg></span><span class="pill-label"></span>`;
}

function setPill(node, view) {
  if (!node.firstChild) node.innerHTML = pillHTML();
  const cls = `pill${view.on ? " on" : ""} look-${view.look}`;
  if (node.className !== cls) node.className = cls;
  if (view.look === "glyph") {
    const g = node.querySelector(".glyph");
    if (g.dataset.name !== view.glyph) { g.dataset.name = view.glyph; g.innerHTML = ICONS[view.glyph] || ""; }
  }
  setText(node.querySelector(".pill-label"), view.label);
}

// ---------------------------------------------------------------- the exchange cards

// Every question gets its own card, keyed by the id the server puts on each event about it: one
// state at a time, his words as they were heard, one plain line of what is being done while it
// works, and the answer.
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
  error: ["Couldn’t answer", "alert"],
};

const cards = new Map();
let current = null;
let lastId = null;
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

function follow(card) { current = card; dirty(); }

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

const playingState = (card) => card.kind === "announce" ? "announcing" : card.kind === "late" ? "late" : "speaking";

function active(card) { card.finished = false; dirty(); }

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
  queueMicrotask(() => { flushQueued = false; render(); });
}

// ---------------------------------------------------------------- what is live right now

let lingerTimer = null;

function liveState(linger) {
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
  const left = c.doneAt + linger - Date.now();
  if (left > 0 && (c.look === "answered" || c.look === "alert")) {
    clearTimeout(lingerTimer);
    lingerTimer = setTimeout(render, left + 30);
    return { kind: c.look === "alert" ? "error" : "answered", card: c };
  }
  return { kind: "idle", card: c };
}

const QUIET = {
  idle: "Say “Sunday,” or type below.",
  muted: "The microphone is off. Sunday listens only for “unmute” until it’s back on.",
  offline: "The Core is out of reach. Trying again…",
};

function describe(state) {
  const c = state.card;
  switch (state.kind) {
    case "listening":
      return { label: "Listening", on: true, look: "bars", asked: "", said: c.you, partial: c.partial };
    case "thinking":
      return { label: "Thinking", look: "spin", asked: "", said: c.you, steps: c.steps.slice(-3) };
    case "speaking":
      return { label: c.label === "Sunday" ? "Speaking" : c.label, on: true, look: "bars", asked: c.you, said: c.reply || c.you };
    case "answered":
      return { label: c.label, look: "dot", asked: c.you, said: c.reply };
    case "error":
      return { label: "Couldn’t answer", look: "glyph", glyph: "alert", asked: c.you, said: c.note, quiet: true };
    case "muted":
      return { label: "Mic off", look: "glyph", glyph: "micOff", said: QUIET.muted, quiet: true };
    case "offline":
      return { label: "Offline", look: "glyph", glyph: "alert", said: QUIET.offline, quiet: true };
    default:
      return { label: "Ready", look: "dot", said: QUIET.idle, quiet: true };
  }
}

// ---------------------------------------------------------------- work in progress

const tasks = new Map();            // id -> { id, label, status, started, ended }

const visibleTasks = () => [...tasks.values()].filter((t) => !(t.id.startsWith("q-") && cards.has(t.id.slice(2))));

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

// ---------------------------------------------------------------- muting, the voice, the devices

let muted = false;
let elevenlabs = null;
let talkMode = null;   // who holds the conversation: "local", "grok" or "elevenlabs" (server/talk.py)
let alwaysOn = null;   // whether Sunday listens all the time, without its name (server/talk.py Always)
let devices = null;

function setMuted(on) { muted = !!on; dirty(); }
function setVoice(on) { elevenlabs = !!on; api.voice(elevenlabs); dirty(); }
function toggleVoice() { if (elevenlabs != null) send({ type: "voice", elevenlabs: !elevenlabs }); }
function setTalk(mode) { talkMode = mode || null; dirty(); }
function pickTalk(mode) { if (talkMode != null && mode !== talkMode) send({ type: "talk", mode }); }
function setAlways(on) { alwaysOn = on == null ? null : !!on; dirty(); }
function toggleAlways() { if (alwaysOn != null) send({ type: "always", on: !alwaysOn }); }
api.onToggleVoice?.(toggleVoice);

// Each ear by what it is, never by brand: the laptop and the desktop; each cube is a speaker.
const EARS = { mac: "Laptop", pc: "Desktop", windows: "Desktop" };
function deviceList() {
  const list = [];
  if (!devices) return list;
  const ears = Array.isArray(devices.ears) ? devices.ears : Object.keys(devices.ears || {});
  for (const e of ears) list.push({ name: EARS[String(e).toLowerCase()] || String(e).replace(/^\w/, (c) => c.toUpperCase()), on: true });
  const cubes = Array.isArray(devices.cubes) ? devices.cubes : [];
  cubes.forEach((c, i) => {
    const off = devices.hw_muted?.includes(c);
    list.push({ name: cubes.length > 1 ? `Speaker ${i + 1}` : "Speaker", on: !off, note: off ? "its mute button is on" : "" });
  });
  return list;
}

// ---------------------------------------------------------------- reconciling with the server

function reconcile(e) {
  if (e.devices) devices = e.devices;
  if (Array.isArray(e.chats)) setChats(e.chats);
  if (e.mind !== undefined) setMind(e.mind);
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
      if (card.audible && !playing.has(card.id)) { card.audible = false; setState(card, card.endState); }
    }
  }
  dirty();
}

function letGoOfEverything() {
  for (const id of [...tasks.keys()]) endTask(id);
  for (const card of cards.values()) {
    if (!card.finished) finish(card, card.endState === "idle" ? null : card.endState);
    if (card.audible) { card.audible = false; setState(card, card.endState); }
  }
}

// ---------------------------------------------------------------- server events

function handle(e) {
  if (e.type === "hello") { reconcile(e); setMuted(e.muted); setVoice(e.elevenlabs); setTalk(e.talk); setAlways(e.always); api.light(!!e.light); return; }
  if (e.type === "sync") { reconcile(e); return; }
  if (e.type === "light") { api.light(!!e.on); return; }
  if (e.type === "voice") { setVoice(e.elevenlabs); return; }
  if (e.type === "talk") { setTalk(e.mode); return; }
  if (e.type === "always") { setAlways(e.on); return; }
  if (e.type === "mute") { setMuted(e.muted); return; }
  // "Sunday, overlay on" opens the popup here, and off closes it.
  if (e.type === "overlay") { api.overlay(!!e.on); return; }
  if (e.type === "canvas_close") { api.canvasClose(e.id, e.by); return; }
  if (e.type === "task") {
    if (e.state === "start") startTask(e);
    else if (e.state === "update") updateTask(e);
    else if (e.state === "end") endTask(e.id);
    return;
  }
  if (e.type === "canvas") { onCanvas(e); return; }
  if (e.type === "chats") { setChats(e.chats); return; }
  if (e.type === "mind") { setMind(e.mind); return; }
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
      else for (const c of cards.values()) if (!c.finished) finish(c);
      break;
  }
}

// ---------------------------------------------------------------- the connection

let socket = null, machine = "mac", connected = false;
let audioPlaying = false;
let unreachableTimer = null, unreachableSaid = false, everConnected = false;

function send(msg) {
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(msg));
}

function reportAudio() { send({ type: "audio", machine, playing: audioPlaying }); }
// The brain answers "is the overlay on" from this: here, whether Sunday's window is open.
function reportOverlay() { send({ type: "overlay", machine, shown: shown.visible, game: null, off: !shown.visible, gameOn: false }); }
api.onComputerAudio((playing) => { audioPlaying = playing; reportAudio(); });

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
      clearTimeout(unreachableTimer); unreachableTimer = null; unreachableSaid = false;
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
      if (!unreachableTimer && !unreachableSaid) {
        unreachableTimer = setTimeout(() => { unreachableSaid = true; dirty(); }, everConnected ? UNREACHABLE_AFTER_MS : 20000);
      }
      if (!opened) i++;
      dirty();
      setTimeout(attempt, delay);
      delay = Math.min(delay * 2, 15000);
    };
  };
  attempt();
  setInterval(() => {
    if (socket && socket.readyState === WebSocket.OPEN && Date.now() - heardAt > SILENT_AFTER_MS) socket.close();
  }, 5000);
}

// ---------------------------------------------------------------- the Pi, asked through main

// Everything that isn't the live feed: asking in words, the truck, the jobs, stopping, the health.
async function pi(kind, args) {
  try {
    const r = await api.pi(kind, args || {});
    return r || { ok: false, error: "No answer." };
  } catch (e) {
    return { ok: false, error: String(e?.message || e) };
  }
}

// ---------------------------------------------------------------- the popup and its pages

// One window, opened from Sunday's mark: a row of tabs (Home, Conversations, Routines, Operations,
// Truck) and, pushed over them with a way back, the dialogue, the settings and the details of an
// answer. A conversation or a routine picked in its list opens over that list the same way.
let tab = "home";
let page = null;                    // dialogue | settings | details, over the tab
const shown = { visible: false };
let settings = { ear: true, live: true, frame: true, login: true, version: "", platform: "" };
// Only the Mac listens for its name itself; Windows has no ear, so no switch for one.
const hears = () => settings.platform !== "win32";

const TABS = [
  ["home", "Now", "home"],
  ["conversations", "Conversations", "chat"],
  ["routines", "Routines", "repeat"],
  ["activity", "Operations", "activity"],
  ["truck", "Truck", "truck"],
];
const PAGES = { dialogue: "Dialogue", settings: "Settings", details: "Details" };
let convoOpen = false, routineOpen = false;

api.onShown((visible) => {
  shown.visible = !!visible;
  reportOverlay();
  if (visible) {
    document.body.classList.remove("arriving");
    void document.body.offsetWidth;
    document.body.classList.add("arriving");
    refreshTab();
    if (tab === "home" && !page) setTimeout(() => $("aAskText").focus(), 30);
  }
  render();
});

// Where he is: a tab, or a page over it.
function showTab(t) {
  if (PAGES[t]) page = t;
  else if (TABS.some(([k]) => k === t)) { tab = t; page = null; }
  else { tab = "home"; page = null; }
  placePage();
  refreshTab();
}

function back() {
  if (page === "details" && detailsShown) { api.detailsClose(); return; }
  if (page) page = null;
  else if (tab === "conversations" && convoOpen) convoOpen = false;
  else if (tab === "routines" && routineOpen) routineOpen = false;
  else { api.hide(); return; }
  placePage();
  if (tab === "conversations") renderConvos(true);
  if (tab === "routines") renderRoutines(true);
}

const deeper = () => !!page || (tab === "conversations" && convoOpen) || (tab === "routines" && routineOpen);

function placePage() {
  const on = page || tab;
  for (const v of document.querySelectorAll(".view")) v.classList.toggle("on", v.dataset.view === on);
  for (const b of nav.querySelectorAll("button")) {
    const here = b.dataset.tab === tab;
    b.classList.toggle("on", here);
    b.setAttribute("aria-selected", String(here));
  }
  $("cStack").classList.toggle("detail", convoOpen);
  $("rStack").classList.toggle("detail", routineOpen);
  $("pBack").hidden = !deeper();
  $("aMark").hidden = deeper();
  $("pSettings").hidden = page === "settings" || page === "details";
  // The field to ask in and the mic are on every tab; only Settings and an answer's details,
  // pushed over the tabs, go without them.
  $("pFoot").hidden = page === "settings" || page === "details";
  // A page pushed over the tabs (the dialogue, the settings, the details) has the way back instead.
  nav.hidden = !!page;
  document.body.classList.toggle("wide", page === "details");
  api.wide?.(page === "details");
  headline();
  reportDetails();
  if (on === "dialogue") scrollThread(true);
}

// The header names where he is, and says one thing about it.
function headline() {
  const on = page || tab;
  const title = page ? PAGES[page] : tab === "home" ? "Sunday" : TABS.find(([k]) => k === tab)[1];
  let sub = "";
  if (on === "home") sub = liveLine();
  else if (on === "conversations") sub = convoLine();
  else if (on === "routines") sub = routinesLine();
  else if (on === "activity") sub = workLine();
  else if (on === "truck") sub = truckLine();
  else if (on === "dialogue") sub = threadSize ? plural(threadSize, "message", "messages") : "Since Sunday opened here";
  else if (on === "settings") sub = settings.version ? `Version ${settings.version}` : "";
  else if (on === "details") sub = detailsShown?.title || "";
  setText($("aTitle"), title);
  setText($("aSub"), sub);
}

function refreshTab() {
  if (!shown.visible) return;
  const on = page || tab;
  if (on === "home") loadHome();
  if (on === "activity") loadJobs();
  if (on === "conversations") loadConvos();
  if (on === "routines") loadRoutines();
  if (on === "truck") { loadTruck(true); loadRoutine(); }
  if (on === "settings") loadSettings(true);
  if (on === "home") { loadTruck(false); if (Date.now() - jobsAt > 30000) loadJobs(); if (!routines) loadRoutines(); }
}

// ---------------------------------------------------------------- building the static parts

$("aMark").innerHTML = SUN;
$("aQuiet").querySelector(".quiet-mark").innerHTML = SUN;
$("pBack").innerHTML = icon("back", "sm");
$("pSettings").innerHTML = icon("gear", "sm");
for (const f of document.querySelectorAll(".send")) f.innerHTML = icon("send", "sm") + SPINNER;
$("detailsEmpty").querySelector(".empty-mark").innerHTML = SUN;

$("pBack").addEventListener("click", back);
$("pSettings").addEventListener("click", () => showTab("settings"));

const nav = $("nav");
for (const [key, label, ic] of TABS) {
  const b = el("button", "tab");
  b.type = "button";
  b.dataset.tab = key;
  b.title = label;
  b.setAttribute("role", "tab");
  b.setAttribute("aria-label", label);
  b.innerHTML = icon(ic);
  const badge = el("span", "badge");
  badge.hidden = true;
  b.append(el("span", "label", label), badge);
  b.addEventListener("click", () => {
    if (tab === key && !page) {
      // Again on the tab he's on: back to its list.
      if (key === "conversations" && convoOpen) { convoOpen = false; placePage(); renderConvos(true); }
      if (key === "routines" && routineOpen) { routineOpen = false; placePage(); renderRoutines(true); }
      return;
    }
    showTab(key);
  });
  nav.append(b);
}

// Stop, beside the voice state while Sunday is talking or working.
$("aStop").addEventListener("click", () => stopTalking());

async function stopTalking() {
  await pi("stop");
}

// ---------------------------------------------------------------- asking in words

function wireAsk(form, input, note) {
  const update = () => form.classList.toggle("ready", !!input.value.trim());
  input.addEventListener("input", update);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || form.classList.contains("busy")) return;
    form.classList.add("busy");
    note.hidden = true;
    input.value = "";
    update();
    // The answer is drawn on Home, so a question asked from another tab goes there to see it.
    if (!page && tab !== "home") showTab("home");
    const r = await pi("ask", { text });
    form.classList.remove("busy");
    if (!r.ok) {
      note.hidden = false;
      note.textContent = r.error || "Sunday didn’t answer that. Try again.";
      input.value = text;
      update();
    }
  });
}
wireAsk($("aAsk"), $("aAskText"), $("aAskNote"));

// The mic beside the field starts a listen here, as if he had said "Sunday". Only a computer that
// listens for "Sunday" itself has one: the Mac.
const talk = $("aTalk");
talk.innerHTML = icon("mic", "sm");
talk.hidden = !/Mac/i.test(navigator.platform || navigator.userAgent) || !api.listen;
talk.addEventListener("click", async () => {
  const ok = await api.listen();
  if (!ok) {
    $("aAskNote").hidden = false;
    $("aAskNote").textContent = "Listening on this computer is off. Turn on This computer in Home to talk here.";
    return;
  }
  $("aAskNote").hidden = true;
  if (!page && tab !== "home") showTab("home");
  talk.classList.add("on");
  setTimeout(() => talk.classList.remove("on"), 1500);
});

// ---------------------------------------------------------------- rendering

function renderNow(prefix, view, state) {
  setPill($(prefix + "Pill"), view);
  const asked = $(prefix + "Asked");
  setText(asked, view.asked || "");
  asked.classList.toggle("plain", !!view.plainAsked);
  const said = $(prefix + "Said");
  setText(said, view.said || "");
  said.classList.toggle("quiet", !!view.quiet);
  said.classList.toggle("tail", !!view.partial);
  setText($(prefix + "Meta"), state.card && !view.quiet ? (state.card.ear ? "Heard here · " : "") + timeOf(state.card.at) : "");
  const steps = $(prefix + "Steps");
  const key = JSON.stringify(view.steps || []);
  if (steps.dataset.key !== key) {
    steps.dataset.key = key;
    steps.replaceChildren(...(view.steps || []).map((s, i, all) => el("span", `chip${i === all.length - 1 ? " cur" : ""}`, s)));
  }
}

function statusLine() {
  if (!connected) return unreachableSaid ? "Core offline" : "Reaching the Core…";
  const waiting = chats.filter((c) => c.status === "waiting").length;
  const working = chats.filter((c) => c.status === "working").length;
  if (waiting) return `${plural(waiting, "conversation needs", "conversations need")} you`;
  if (working) return `${plural(working, "conversation", "conversations")} in progress`;
  return mind?.mood || "Online";
}

let lastTray = "";
let settingsKey = "";
let lastCaption = "";

function render() {
  const state = liveState(ANSWER_LINGER_MS);
  const view = describe(state);

  // The mark: lit while something is going on, hollow while offline.
  $("aMark").classList.toggle("live", ["listening", "thinking", "speaking"].includes(state.kind));
  $("aMark").classList.toggle("offline", state.kind === "offline");
  renderNow("a", view, state);
  // Home shows the voice only while there's something to see: an exchange, the mic off, offline.
  $("aNow").hidden = state.kind === "idle";
  $("aNow").classList.toggle("quiet", !!view.quiet);

  const running = visibleTasks().filter((t) => !t.ended);
  const talking = ["speaking", "thinking"].includes(state.kind);
  $("aStop").hidden = !connected || !talking;

  // The tabs carry what needs him: conversations waiting, operations going, routines failing.
  const waiting = chats.filter((c) => c.status === "waiting").length;
  const failing = routines ? allRoutines().filter((r) => r.result === "failed").length : 0;
  const busy = running.length + activeJobs();
  for (const b of nav.querySelectorAll("button")) {
    const k = b.dataset.tab;
    const n = k === "conversations" ? waiting : k === "activity" ? busy : k === "routines" ? failing : 0;
    const badge = b.querySelector(".badge");
    badge.hidden = !n;
    setText(badge, n ? String(n) : "");
  }

  renderLive();
  renderChats();
  renderThread();
  renderLiveTasks(running);
  headline();
  const sKey = `${muted}:${elevenlabs}:${talkMode}:${alwaysOn}:${connected}:${unreachableSaid}:${JSON.stringify(deviceList())}:${mind?.mood}:${JSON.stringify(mind?.attention || {})}`;
  if (page === "settings" && sKey !== settingsKey) { settingsKey = sKey; renderSettings(); }

  // The mark moves with the voice; the caption by it follows an exchange he started.
  const trayKind = state.kind === "answered" || state.kind === "error" ? "idle" : state.kind;
  if (trayKind !== lastTray) { lastTray = trayKind; api.tray(trayKind); }
  const caption = captionFor();
  const key = JSON.stringify(caption);
  if (key !== lastCaption) { lastCaption = key; api.live(caption); }
}

// What each tab's header says about it, and Home's ways into them.
function convoLine() {
  if (chats.length) return `${plural(chats.length, "conversation", "conversations")} open`;
  return connected ? "None open right now" : "Reaching the Core…";
}

function routinesLine() {
  if (!routines) return routinesError ? "Couldn’t read them" : "Reading the routines…";
  const all = allRoutines();
  const running = all.filter((r) => r.result === "running").length;
  const failed = all.filter((r) => r.result === "failed").length;
  return [plural(all.length, "routine", "routines"), running ? `${running} running` : "", failed ? `${failed} failed` : ""]
    .filter(Boolean).join(" · ");
}

function workLine() {
  const running = visibleTasks().filter((t) => !t.ended).length;
  return running ? `${plural(running, "thing", "things")} in progress` : jobsLine();
}

// The caption by the mark: only for an exchange he started, never an announcement.
const EXCHANGE = new Set(["listening", "thinking", "speaking", "answered", "error"]);
function captionFor() {
  const state = liveState(CAPTION_LINGER_MS);
  if (!EXCHANGE.has(state.kind) || !state.card || state.card.kind === "announce" || state.card.kind === "late") return null;
  const view = describe(state);
  const step = view.steps?.length ? view.steps[view.steps.length - 1] : "";
  return { label: view.label, on: !!view.on, look: view.look, glyph: view.glyph || "", asked: step || view.asked || "",
    step: !!step, said: view.said || "", partial: !!view.partial, quiet: !!view.quiet, at: timeOf(state.card.at) };
}

// ---------------------------------------------------------------- the conversations

// Every Claude session running on the Pi, the Mac and the PC, as one list from the Pi (chats.py),
// called conversations on screen: waiting on him first, then working, then failed, then done.
// Which machine one is on is never shown: it's one list.
let chats = [];
const CHAT_WORDS = { waiting: "Needs you", working: "In progress", error: "Stopped", idle: "At rest" };

function setChats(list) {
  chats = (list || []).filter((c) => c && c.id);
  dirty();
}

function span(ms) {
  const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (s < 60) return "under a minute";
  if (s < 3600) return `${Math.round(s / 60)} min`;
  if (s < 86400) return `${Math.round(s / 3600)} h`;
  return `${Math.round(s / 86400)} d`;
}

function renderChats() {
  // The Conversations page draws itself (renderConvos): it holds the history too.
  renderConvos();
}

// ---------------------------------------------------------------- Home: what Sunday is doing now

// Everything Sunday has going this second, across every computer, the Core, the routines and the
// truck: what waits on him first, then the rest newest first. Each shows the step it's on, from
// the Core's live list, with the controls that act on it. With nothing going, Home is all but
// empty: what finished lately and the next two things Sunday starts on its own.
const TRUCK_LIVE_MS = 15 * 60000;
let homeTimer = null;

function loadHome() {
  clearTimeout(homeTimer);
  if (!(tab === "home" && !page && shown.visible)) return;
  loadJobs();
  loadRoutines();
  loadTruck();
  homeTimer = setTimeout(loadHome, 30000);
}

function liveItems() {
  const out = [];
  for (const c of chats) {
    if (c.status === "waiting") out.push({ kind: "wait", c, at: c.since || c.at || 0 });
    else if (c.status === "working") out.push({ kind: "chat", c, at: c.since || c.at || 0 });
  }
  for (const r of routines ? allRoutines() : []) {
    if (r.result === "running") out.push({ kind: "routine", r, at: msOf(r.last) || 0 });
  }
  const t = truck?.truck, tAt = toMs(t?.at);
  if (t?.ignition_on && tAt && Date.now() - tAt < TRUCK_LIVE_MS) out.push({ kind: "truck", t, at: tAt });
  return out.sort((a, b) => (a.kind === "wait" ? 0 : 1) - (b.kind === "wait" ? 0 : 1) || b.at - a.at);
}

function liveLine() {
  if (!connected) return statusLine();
  const items = liveItems();
  const waiting = items.filter((i) => i.kind === "wait").length;
  if (!items.length) return "Nothing going";
  return [plural(items.length, "thing going", "things going"), waiting ? `${waiting} ${waiting === 1 ? "needs" : "need"} you` : ""]
    .filter(Boolean).join(" · ");
}

function liveButton(label, glyph, onClick, ink) {
  const b = el("button", `pillbtn small${ink ? " ink" : ""}`);
  b.type = "button";
  if (glyph) { const g = el("span", "glyph-xs"); g.innerHTML = icon(glyph); b.append(g); }
  b.append(document.createTextNode(label));
  b.addEventListener("click", (e) => { e.stopPropagation(); onClick(b); });
  return b;
}

// Stop asks once more before it stops anything.
function stopJob(b, id) {
  if (b.dataset.sure !== "1") {
    b.dataset.sure = "1";
    b.lastChild.textContent = "Stop it?";
    b.classList.add("ink");
    setTimeout(() => { b.dataset.sure = ""; b.lastChild.textContent = "Stop"; b.classList.remove("ink"); }, 4000);
    return;
  }
  b.disabled = true;
  pi("jobStop", { id }).then(() => loadJobs());
}

function liveRow(it) {
  const row = el("div", `live-item${it.kind === "wait" ? " waits" : ""}`);
  const top = el("div", "live-top");
  // The same status dot as Conversations and Routines, with its word leading the line under it.
  const dot = el("span", `cdot ${it.kind === "wait" ? "waiting" : "working"}`);
  dot.setAttribute("aria-hidden", "true");
  let title = "", line = "", since = it.at, acts = [];
  const word = it.kind === "wait" ? CHAT_WORDS.waiting : it.kind === "chat" ? CHAT_WORDS.working : ROUTINE_WORDS.running;
  if (it.kind === "wait" || it.kind === "chat") {
    const c = it.c;
    title = c.title;
    line = c.doing || (it.kind === "wait" ? c.said : c.summary) || "";
    if (c.id.startsWith("job-")) acts.push(liveButton("Stop", "stop", (b) => stopJob(b, c.id.slice(4))));
    if (canOpen(c)) acts.push(liveButton("Open", "open", () => openConvo(c), it.kind === "wait"));
    else acts.push(liveButton("Details", null, () => { showTab("conversations"); openConvoDetail(c.id); }));
  } else if (it.kind === "routine") {
    title = it.r.name;
    line = it.r.summary || "";
    acts.push(liveButton("Details", null, () => { showTab("routines"); openRoutineDetail(it.r.id); }));
  } else {
    title = "Truck";
    line = truckWords(it.t).facts || "";
    acts.push(liveButton("Controls", null, () => showTab("truck")));
  }
  const time = el("span", "live-time");
  if (since) { time.dataset.started = since; time.dataset.ended = 0; time.textContent = lasted(Date.now() - since); }
  top.append(dot, el("b", "live-title", title), time);
  const said = el("div", it.kind === "wait" ? "live-ask" : "live-step");
  said.append(el("b", null, word), document.createTextNode(line ? ` · ${line}` : ""));
  row.append(top, said);
  if (acts.length) { const a = el("div", "live-acts"); a.append(...acts); row.append(a); }
  row.title = title;
  return row;
}

const clock = (ms) => {
  const d = new Date(ms), t = new Date();
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toDateString() === t.toDateString() ? time
    : d.toDateString() === new Date(t.getTime() + DAY_MS).toDateString() ? `Tomorrow ${time}`
    : `${d.toLocaleDateString([], { weekday: "short" })} ${time}`;
};

function renderLive() {
  const items = liveItems();
  const idle = liveState(ANSWER_LINGER_MS).kind === "idle";
  const finished = (jobs?.jobs || []).filter((j) => j.status === "done" && Date.now() - (toMs(j.ended) || 0) < 12 * 3600000)
    .sort((a, b) => (toMs(b.ended) || 0) - (toMs(a.ended) || 0)).slice(0, 3).map((j) => j.label).filter(Boolean);
  const next = (routines ? allRoutines() : []).filter((r) => r.next && msOf(r.next) > Date.now() && r.enabled !== false)
    .sort((a, b) => msOf(a.next) - msOf(b.next)).slice(0, 2);
  const key = JSON.stringify([items.map((i) => [i.kind, i.c?.id || i.r?.id || "truck", i.c?.status, i.c?.doing, i.c?.said, i.c?.title, i.r?.summary, i.t?.at]),
    idle, connected, finished, next.map((r) => [r.id, r.next])]);
  const box = $("aLive");
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren(...items.map(liveRow));
  const quiet = connected && !items.length && idle;
  $("aQuiet").hidden = !quiet;
  setText($("aQuietSaid"), finished.length ? `Finished lately: ${finished.join(", ")}.` : "Nothing running right now.");
  $("aNextBlock").hidden = !quiet || !next.length;
  $("aNext").replaceChildren(...next.map((r) => {
    const b = el("button", "row");
    b.type = "button";
    b.append(el("span", "what", r.name), el("span", "sub2", clock(msOf(r.next))));
    b.addEventListener("click", () => { showTab("routines"); openRoutineDetail(r.id); });
    return b;
  }));
}

// ---------------------------------------------------------------- the Conversations page

// Every conversation he has had, everywhere, in one place: the live ones from the Core's list,
// the last month of past sessions from every machine (the Core reads them on demand), and the
// chats kept on claude.ai, read by this app with his own sign-in. On the left, the list to find
// one in, searchable and filtered; on the right, the one he picked: where it stands, its last
// exchange, and the way back into it.
const DAY_MS = 86400000;
let convoPast = null, convoPastAt = 0, convoPastError = "";
let webChats = null, webState = "unknown", webError = "";   // unknown | connected | signin | error
let convoPick = null, convoFilter = "all", convoQuery = "", convoShown = 120;
let convoTimer = null, convoLoading = false;
const convoExtra = new Map();      // chat id -> { asked, said, turns, log } fetched for the detail
const convoLogs = new Map();       // chat id -> { log, at, loading } read off the machine it's on
const FILTERS = [["all", "All"], ["needs", "Needs you"], ["active", "Active"], ["past", "Past"]];
const STATE_WORDS = { ...CHAT_WORDS, closed: "Closed" };

async function loadConvos(force) {
  clearTimeout(convoTimer);
  if (convoLoading) return;
  convoLoading = true;
  const [past, web] = await Promise.all([
    !force && convoPast && Date.now() - convoPastAt < 60000 ? null : api.pi("history"),
    api.webChats ? api.webChats() : null,
  ]);
  if (past) {
    if (past.ok && Array.isArray(past.data?.past)) { convoPast = past.data.past; convoPastError = ""; convoPastAt = Date.now(); }
    else convoPastError = past.error || "The past conversations didn’t answer.";
  }
  if (web) {
    if (web.ok) { webChats = web.chats || []; webState = "connected"; webError = ""; }
    else { webState = web.signin ? "signin" : "error"; webError = web.error || ""; if (web.signin) webChats = null; }
  }
  convoLoading = false;
  renderConvos(true);
  if (tab === "conversations" && !page && shown.visible) convoTimer = setTimeout(() => loadConvos(), 60000);
}

// One list, the most recent first, wherever each one is.
function allConvos() {
  const out = [], ids = new Set();
  for (const c of chats) { ids.add(c.id); out.push({ ...c, live: true }); }
  for (const c of convoPast || []) if (!ids.has(c.id)) { ids.add(c.id); out.push(c); }
  for (const c of webChats || []) {
    if (ids.has(c.id)) continue;
    ids.add(c.id);
    out.push({ ...c, status: Date.now() - c.at < DAY_MS ? "idle" : "closed", on: "web" });
  }
  return out.sort((a, b) => (b.at || 0) - (a.at || 0));
}

const isActive = (c) => c.live || ["waiting", "working", "error"].includes(c.status) || (c.status === "idle" && Date.now() - (c.at || 0) < DAY_MS);
const passes = {
  all: () => true,
  needs: (c) => c.status === "waiting" || c.status === "error",
  active: isActive,
  past: (c) => !isActive(c),
};

function matches(c, q) {
  if (!q) return true;
  const hay = `${c.title} ${c.summary || ""} ${c.project || ""} ${c.asked || ""} ${c.said || ""}`.toLowerCase();
  return q.split(/\s+/).every((w) => hay.includes(w));
}

// Where a conversation falls in the list: by day, then by month.
function bucket(c, now) {
  const d = new Date(c.at || 0), t = new Date(now);
  const start = new Date(t.getFullYear(), t.getMonth(), t.getDate()).getTime();
  if (c.at >= start) return "Today";
  if (c.at >= start - DAY_MS) return "Yesterday";
  if (c.at >= start - 6 * DAY_MS) return "Earlier this week";
  if (d.getFullYear() === t.getFullYear()) return d.toLocaleDateString(undefined, { month: "long" });
  return d.toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

// A time as short as a list can hold it: 4m, 2h, Tue, Nov 4.
function shortWhen(ms) {
  if (!ms) return "";
  const s = (Date.now() - ms) / 1000;
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  const d = new Date(ms);
  if (s < 6 * 86400) return d.toLocaleDateString(undefined, { weekday: "short" });
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function longWhen(ms) {
  if (!ms) return "";
  const d = new Date(ms);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleString(undefined, { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }), hour: "numeric", minute: "2-digit" });
}

function convoRow(c) {
  const row = el("button", `c-row${convoPick === c.id ? " sel" : ""}`);
  row.type = "button";
  row.dataset.id = c.id;
  row.setAttribute("role", "option");
  row.setAttribute("aria-selected", String(convoPick === c.id));
  const dot = el("span", `cdot ${c.status}`);
  dot.setAttribute("aria-hidden", "true");
  row.append(dot, el("span", "c-title", c.title), el("span", "c-time", shortWhen(c.at)));
  const line = c.summary || c.asked || c.said || "";
  if (c.project || line) {
    const sub = el("span", "c-sub");
    if (c.project) sub.append(el("b", null, c.project), document.createTextNode(line ? ` · ${line}` : ""));
    else sub.textContent = line;
    row.append(sub);
  }
  row.title = c.title;
  row.addEventListener("click", () => openConvoDetail(c.id));
  return row;
}

function pickConvo(id, scroll) {
  convoPick = id;
  renderConvos(true);
  if (scroll) $("cList").querySelector(`.c-row[data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest" });
}

// A conversation picked in the list opens over it, with the way back in the header.
function openConvoDetail(id) {
  convoPick = id;
  convoOpen = true;
  placePage();
  renderConvos(true);
  $("cDetail").scrollTop = 0;
}

// It can be opened where it lives: the Claude app on this computer, for its own sessions and for
// the chats.
const canOpen = (c) => !!c.link && (c.on === "desk" || c.on === "web");
function openConvo(c) { if (canOpen(c)) api.openLink(c.link); }

function renderConvos(force) {
  if (!$("cList")) return;
  const now = Date.now();
  const every = allConvos();
  const q = convoQuery.trim().toLowerCase();
  const found = every.filter((c) => matches(c, q));
  const shownList = found;
  const key = JSON.stringify([shownList.map((c) => [c.id, c.status, c.title, c.at, c.summary]), convoPick, q,
    convoShown, webState, connected, !!convoPast, convoPastError, Math.floor(now / 60000)]);
  const list = $("cList");
  if (!force && list.dataset.key === key) return;
  list.dataset.key = key;

  $("cFilter").hidden = true;

  // The list, newest first, grouped by day and month.
  const out = [];
  let group = "", groupHead = null, count = 0;
  for (const c of shownList.slice(0, convoShown)) {
    const g = bucket(c, now);
    if (g !== group) {
      if (groupHead) groupHead.querySelector(".n").textContent = String(count);
      group = g; count = 0;
      groupHead = el("div", "cl-group");
      groupHead.append(el("span", null, g), el("span", "n"));
      out.push(groupHead);
    }
    count++;
    out.push(convoRow(c));
  }
  if (groupHead) groupHead.querySelector(".n").textContent = String(count);
  if (shownList.length > convoShown) {
    const more = el("button", "cl-more", `Show ${Math.min(120, shownList.length - convoShown)} more`);
    more.type = "button";
    more.addEventListener("click", () => { convoShown += 120; renderConvos(true); });
    out.push(more);
  }
  if (!out.length) {
    const why = !connected && !convoPast ? "The conversations come back with the Core."
      : q ? `Nothing matches “${convoQuery.trim()}”.`
      : convoPast == null && !convoPastError ? "Gathering every conversation…" : "No conversations yet.";
    out.push(el("div", "cl-empty", why));
  }
  const scrollTop = list.scrollTop;
  list.replaceChildren(...out);
  list.scrollTop = scrollTop;

  // The foot: how far back it reaches, and the chats' sign-in while there isn't one.
  const foot = $("cFoot");
  foot.replaceChildren();
  const words = el("div", "grow");
  if (webState === "signin" || webState === "unknown") {
    words.append(el("b", null, "Bring in the rest"), document.createTextNode("Sign in once and every conversation joins this list."));
    const b = el("button", "pillbtn ink", "Sign in");
    b.type = "button";
    b.disabled = webState === "unknown";
    b.addEventListener("click", async () => {
      b.disabled = true;
      setText(b, "Waiting…");
      await api.webChatsSignIn();
      loadConvos(true);
    });
    foot.append(words, b);
  } else {
    const n = every.length;
    words.append(document.createTextNode(`${plural(n, "conversation", "conversations")}.`));
    if (convoPastError || webState === "error") words.append(el("b", null, convoPastError || webError || "Some couldn’t be read."));
    const r = el("button", "icon-btn");
    r.type = "button";
    r.title = "Refresh";
    r.setAttribute("aria-label", "Refresh");
    r.innerHTML = icon("refresh");
    r.addEventListener("click", () => loadConvos(true));
    foot.append(words, r);
  }

  renderConvoDetail(every.find((c) => c.id === convoPick) || null);
}

function fact(k, v) {
  const f = el("div", "fact");
  f.append(el("div", "k", k), el("div", "v", v));
  return f;
}

function renderConvoDetail(c) {
  const box = $("cDetail");
  const extra = c && convoExtra.get(c.id);
  // A Code session's whole conversation is read off its machine when it's picked, and again
  // whenever it has moved on since.
  if (c && ["core", "desk", "pc"].includes(c.on) && !String(c.id).startsWith("job-")) {
    const had = convoLogs.get(c.id);
    if (!had || (!had.loading && (c.at || 0) > had.at && Date.now() - had.read > 8000)) {
      const at = c.at || 0;
      convoLogs.set(c.id, { ...(had || {}), loading: true, at, read: Date.now() });
      pi("chatLog", { id: c.id, on: c.on }).then((r) => {
        const log = r?.ok && Array.isArray(r.data?.log) ? r.data.log : had?.log;
        convoLogs.set(c.id, { log, at, read: Date.now(), failed: !log });
        if (convoPick === c.id) renderConvos(true);
      });
    }
  }
  const logOf = convoLogs.get(c?.id);
  const key = JSON.stringify([c && [c.id, c.status, c.title, c.summary, c.asked, c.said, c.at, c.turns], extra, logOf?.log?.length, logOf?.log?.at(-1)?.text?.length, logOf?.loading, Math.floor(Date.now() / 60000)]);
  if (box.dataset.key === key) return;
  const sameChat = box.dataset.id === String(c?.id);
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  const keepAt = box.scrollTop;
  box.dataset.key = key;
  box.dataset.id = String(c?.id);
  if (!c) {
    const empty = el("div", "empty");
    const m = el("div", "empty-mark");
    m.innerHTML = icon("chat");
    empty.append(m, el("div", "empty-title", "Pick a conversation"),
      el("div", "empty-text", "Its state, where it stands and the whole conversation show here."));
    box.replaceChildren(empty);
    return;
  }
  // A web chat is read when it's first picked.
  if (c.on === "web" && !extra && c.org && c.uuid && api.webChat) {
    convoExtra.set(c.id, { loading: true });
    api.webChat(c.org, c.uuid).then((r) => { convoExtra.set(c.id, r?.ok ? r : { failed: true }); renderConvoDetail(c); });
  }
  const asked = c.asked || extra?.asked || "", said = c.said || extra?.said || "";
  const turns = c.turns || extra?.turns || 0;

  const inner = el("div", "cd-inner");
  const top = el("div", "cd-top");
  const pill = el("span", `state-pill ${c.status}`);
  pill.append(el("span", `cdot ${c.status}`), document.createTextNode(STATE_WORDS[c.status] || "At rest"));
  top.append(pill);
  if (c.project) top.append(el("span", "meta", c.project));
  top.append(el("span", "sp"));
  if (canOpen(c)) {
    const open = el("button", "pillbtn ink", "Open");
    open.type = "button";
    open.title = "Open it";
    open.addEventListener("click", () => openConvo(c));
    top.append(open);
  }
  inner.append(top, el("h2", "cd-title", c.title));

  const facts = el("div", "cd-facts");
  if (c.created) facts.append(fact("Started", longWhen(c.created)));
  if (c.at) facts.append(fact("Last active", ago(c.at)));
  if (turns) facts.append(fact("Turns", String(turns)));
  if (facts.childElementCount) inner.append(facts);

  if (c.summary) {
    const sec = el("div", "cd-sec");
    const stands = el("div", "cd-stands");
    const g = el("span", "glyph-sm");
    g.innerHTML = icon(c.status === "error" ? "alert" : c.status === "waiting" ? "chat" : "check");
    stands.append(g, el("div", "t", c.summary));
    sec.append(el("div", "cd-label", "Where it stands"), stands);
    inner.append(sec);
  }

  const sec = el("div", "cd-sec");
  sec.append(el("div", "cd-label", "Conversation"));
  const ex = el("div", "cd-exchange");
  const whole = (c.on === "web" ? extra?.log : logOf?.log) || [];
  if (whole.length) {
    for (const m of whole) ex.append(el("div", `bubble ${m.who === "you" ? "you" : "them"} whole`, m.text));
  } else if ((c.on === "web" ? extra?.loading : logOf?.loading) && !asked && !said) {
    ex.append(el("div", "cd-loading", "Reading it…"));
  } else {
    if (asked) ex.append(el("div", "bubble you whole", asked));
    if (said) ex.append(el("div", "bubble them whole", said));
    if (logOf?.loading) ex.append(el("div", "cd-loading", "Reading the rest…"));
    else if (!asked && !said) ex.append(el("div", "cd-loading", (extra?.failed || logOf?.failed) ? "It couldn’t be read just now." : "Nothing to show from it."));
  }
  sec.append(ex);
  inner.append(sec);
  box.replaceChildren(inner);
  // A new pick opens at the latest message; a refresh keeps his place unless he was at the end.
  box.scrollTop = !sameChat || atEnd ? box.scrollHeight : keepAt;
}

// The search, the filter keys and moving through the list from the keyboard.
$("cSearchGlyph").innerHTML = icon("search");
$("cSearch").addEventListener("input", (e) => { convoQuery = e.target.value; convoShown = 120; renderConvos(true); });
document.addEventListener("keydown", (e) => {
  if (tab !== "conversations" || page) return;
  const inSearch = document.activeElement === $("cSearch");
  if (e.key === "/" && !inSearch && !(e.target instanceof HTMLInputElement)) { e.preventDefault(); $("cSearch").focus(); return; }
  if (e.key === "Escape" && inSearch) { if (convoQuery) { $("cSearch").value = ""; convoQuery = ""; renderConvos(true); } else $("cSearch").blur(); e.stopPropagation(); return; }
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "Enter") return;
  if (e.key === "Enter") {
    const c = allConvos().find((x) => x.id === convoPick);
    if (!c) return;
    e.preventDefault();
    if (convoOpen) openConvo(c);
    else openConvoDetail(c.id);
    return;
  }
  if (convoOpen) return;
  const rows = [...$("cList").querySelectorAll(".c-row")];
  if (!rows.length) return;
  const at = rows.findIndex((r) => r.dataset.id === convoPick);
  e.preventDefault();
  const next = rows[Math.max(0, Math.min(rows.length - 1, at + (e.key === "ArrowDown" ? 1 : -1)))];
  if (next) pickConvo(next.dataset.id, true);
}, true);
setInterval(() => { if (shown.visible && tab === "conversations") renderConvos(); }, 30000);

// ---------------------------------------------------------------- the Routines page

// Everything that runs on a clock, in one place: the Core's own routines (its crontab and
// timers, read where they live by routines.py) and the routines in Claude, which this app reads
// with the same claude.ai sign-in as the chats and hands to the Core, so the phone sees them too.
// On the left, the list by what is happening and what runs next; on the right, the one picked:
// its schedule, how its last run went, what it does, and the end of its log.
let routines = null, routinesError = "", routinesAt = 0, routinesTimer = null, routinesLoading = false;
let cloudState = "unknown";            // unknown | connected | signin | error
let routinePick = null, routineFilter = "all", routineQuery = "";
const routineLogs = new Map();         // id -> { lines, at } | { loading } | { failed }
const ROUTINE_FILTERS = [["all", "All"], ["failing", "Failing"]];
const ROUTINE_WORDS = { running: "Running", failed: "Failed", ok: "Healthy", paused: "Paused", "": "Scheduled" };
const ROUTINE_DOT = { running: "working", failed: "error", ok: "idle", paused: "closed", "": "idle" };

async function loadRoutines(force) {
  clearTimeout(routinesTimer);
  if (routinesLoading) return;
  routinesLoading = true;
  const first = await api.pi("routines");
  takeRoutines(first);
  routinesLoading = false;
  renderRoutines(true);
  // The routines in Claude are read now and then (every five minutes at most), and the list is
  // read again from the Core once they have been passed on.
  if (api.claudeRoutines) {
    api.claudeRoutines(force).then(async (r) => {
      cloudState = r?.ok ? "connected" : r?.signin ? "signin" : r?.connected === false ? "error" : cloudState;
      if (r?.ok && r.fresh !== false) takeRoutines(await api.pi("routines"));
      renderRoutines(true);
    });
  }
  if (tab === "routines" && !page && shown.visible) routinesTimer = setTimeout(() => loadRoutines(), 60000);
}

function takeRoutines(r) {
  if (r?.ok && Array.isArray(r.data?.core)) {
    routines = r.data;
    routinesError = "";
    routinesAt = Date.now();
    if (cloudState === "unknown" && (r.data.cloud || []).length) cloudState = "kept";
  } else routinesError = r?.error || r?.data?.reason || "The routines didn’t answer.";
}

const msOf = (s) => (s ? s * 1000 : null);
function allRoutines() {
  const core = (routines?.core || []).map((r) => ({ ...r }));
  const cloud = (routines?.cloud || []).map((r) => ({ ...r, result: r.enabled === false ? "paused" : r.result || "" }));
  const rank = { running: 0, failed: 1 };
  return [...core, ...cloud].sort((a, b) => (rank[a.result] ?? 5) - (rank[b.result] ?? 5)
    || (a.next == null) - (b.next == null) || (a.next || 0) - (b.next || 0) || a.name.localeCompare(b.name));
}

const routinePasses = {
  all: () => true,
  failing: (r) => r.result === "failed",
};

function routineMatches(r, q) {
  if (!q) return true;
  const hay = `${r.name} ${r.schedule || ""} ${r.about || ""} ${r.summary || ""}`.toLowerCase();
  return q.split(/\s+/).every((w) => hay.includes(w));
}

// Where a routine falls in the list: what is happening, then by when it runs next.
function routineBucket(r, now) {
  if (r.result === "running") return "Running now";
  if (r.result === "failed") return "Failing";
  if (r.result === "paused" || r.enabled === false) return "Paused";
  const next = msOf(r.next);
  if (!next) return "Not scheduled";
  if (next - now < 3600000) return "Within the hour";
  const t = new Date(now);
  const end = new Date(t.getFullYear(), t.getMonth(), t.getDate() + 1).getTime();
  if (next < end) return "Later today";
  if (next < end + DAY_MS) return "Tomorrow";
  return "This week";
}

// How long until a time, as short as a list can hold it: in 4m, in 2h, Tue.
function untilShort(ms) {
  if (!ms) return "";
  const s = (ms - Date.now()) / 1000;
  if (s < 60) return "now";
  if (s < 3600) return `in ${Math.round(s / 60)}m`;
  if (s < 86400) return `in ${Math.round(s / 3600)}h`;
  return new Date(ms).toLocaleDateString(undefined, { weekday: "short" });
}
function untilLong(ms) {
  if (!ms) return "";
  const s = (ms - Date.now()) / 1000;
  const at = new Date(ms).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }).replace(/\s/g, "\u00a0");
  if (s < 60) return "Any moment";
  if (s < 3600) return `In ${Math.round(s / 60)} min · ${at}`;
  if (s < 86400 && new Date(ms).getDate() === new Date().getDate()) return `Today at ${at}`;
  if (s < 2 * 86400) return `Tomorrow at ${at}`;
  return longWhen(ms);
}

function routineRow(r) {
  const row = el("button", `c-row${routinePick === r.id ? " sel" : ""}`);
  row.type = "button";
  row.dataset.id = r.id;
  row.setAttribute("role", "option");
  row.setAttribute("aria-selected", String(routinePick === r.id));
  const dot = el("span", `cdot ${ROUTINE_DOT[r.result] || "idle"}`);
  dot.setAttribute("aria-hidden", "true");
  const hot = r.result === "running" || r.result === "failed";
  row.append(dot, el("span", "c-title", r.name),
    el("span", `c-time${r.result === "failed" ? " failed" : ""}`, hot ? ROUTINE_WORDS[r.result] : r.result === "paused" ? "Paused" : untilShort(msOf(r.next))));
  const sub = el("span", "c-sub");
  sub.append(document.createTextNode(r.schedule || ""));
  row.append(sub);
  row.title = r.name;
  row.addEventListener("click", () => openRoutineDetail(r.id));
  return row;
}

function pickRoutine(id, scroll) {
  routinePick = id;
  renderRoutines(true);
  if (scroll) $("rList").querySelector(`.c-row[data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest" });
}

function openRoutineDetail(id) {
  routinePick = id;
  routineOpen = true;
  placePage();
  renderRoutines(true);
  $("rDetail").scrollTop = 0;
}

function renderRoutines(force) {
  if (!$("rList")) return;
  const now = Date.now();
  const every = allRoutines();
  const q = routineQuery.trim().toLowerCase();
  const found = every.filter((r) => routineMatches(r, q));
  const shownList = found.filter(routinePasses[routineFilter]);
  const key = JSON.stringify([shownList.map((r) => [r.id, r.result, r.next, r.last, r.name]), routinePick, routineFilter, q,
    cloudState, routinesError, !!routines, Math.floor(now / 60000)]);
  const list = $("rList");
  if (!force && list.dataset.key === key) return;
  list.dataset.key = key;

  $("rFilter").replaceChildren(...ROUTINE_FILTERS.map(([k, label]) => {
    const b = el("button");
    b.type = "button";
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(routineFilter === k));
    b.className = routineFilter === k ? "on" : "";
    const n = found.filter(routinePasses[k]).length;
    b.append(document.createTextNode(label), el("span", `n${k === "failing" && n ? " bad" : ""}`, n ? String(n) : ""));
    b.addEventListener("click", () => { routineFilter = k; renderRoutines(true); });
    return b;
  }));

  const out = [];
  let group = "", head = null, count = 0;
  for (const r of shownList) {
    const g = routineBucket(r, now);
    if (g !== group) {
      if (head) head.querySelector(".n").textContent = String(count);
      group = g; count = 0;
      head = el("div", "cl-group");
      head.append(el("span", null, g), el("span", "n"));
      out.push(head);
    }
    count++;
    out.push(routineRow(r));
  }
  if (head) head.querySelector(".n").textContent = String(count);
  if (!out.length) {
    const why = !routines ? (routinesError || "Reading the routines…")
      : q ? `Nothing matches “${routineQuery.trim()}”.`
      : routineFilter === "failing" ? "Nothing is failing."
      : "No routines yet.";
    out.push(el("div", "cl-empty", why));
  }
  const top = list.scrollTop;
  list.replaceChildren(...out);
  list.scrollTop = top;

  // The foot: what the list holds, and the cloud's sign-in while there isn't one.
  const foot = $("rFoot");
  foot.replaceChildren();
  const words = el("div", "grow");
  const nCore = every.filter((r) => r.on === "core").length, nCloud = every.filter((r) => r.on === "cloud").length;
  if (cloudState === "signin" || (cloudState === "unknown" && !nCloud)) {
    words.append(el("b", null, "Bring in the rest of the routines"), document.createTextNode("Sign in once and they join this list."));
    const b = el("button", "pillbtn ink", "Sign in");
    b.type = "button";
    b.disabled = cloudState === "unknown";
    b.addEventListener("click", async () => {
      b.disabled = true;
      setText(b, "Waiting…");
      await api.webChatsSignIn();
      loadRoutines(true);
    });
    foot.append(words, b);
  } else {
    const kept = routines?.cloud_at ? msOf(routines.cloud_at) : null;
    words.append(document.createTextNode(`${plural(nCore + nCloud, "routine", "routines")}.`));
    if (routinesError) words.append(el("b", null, routinesError));
    else if (kept && Date.now() - kept > 15 * 60000) words.append(el("b", null, `Some as of ${ago(kept)}`));
    const r = el("button", "icon-btn");
    r.type = "button";
    r.title = "Refresh";
    r.setAttribute("aria-label", "Refresh");
    r.innerHTML = icon("refresh");
    r.addEventListener("click", () => { routineLogs.clear(); loadRoutines(true); });
    foot.append(words, r);
  }

  renderRoutineDetail(shownList.find((r) => r.id === routinePick) || null);
}

function renderRoutineDetail(r) {
  const box = $("rDetail");
  const logged = r && routineLogs.get(r.id);
  const key = JSON.stringify([r && [r.id, r.result, r.next, r.last, r.summary, r.about, r.schedule], logged, Math.floor(Date.now() / 60000)]);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.scrollTop = 0;
  if (!r) {
    const empty = el("div", "empty");
    const m = el("div", "empty-mark");
    m.innerHTML = icon("repeat");
    empty.append(m, el("div", "empty-title", "Pick a routine"),
      el("div", "empty-text", "Its schedule, its last run and what it does show here."));
    box.replaceChildren(empty);
    return;
  }
  // A Core routine's log is read when it's first picked, and again after a minute.
  if (r.on === "core" && (!logged || (!logged.loading && Date.now() - (logged.at || 0) > 60000))) {
    routineLogs.set(r.id, { ...(logged || {}), loading: !logged?.lines });
    api.pi("routineLog", { id: r.id }).then((x) => {
      routineLogs.set(r.id, x.ok && x.data?.ok ? { lines: x.data.lines || [], at: Date.now() } : { failed: true, at: Date.now() });
      if (routinePick === r.id) renderRoutineDetail(r);
    });
  }

  const inner = el("div", "cd-inner");
  const top = el("div", "cd-top");
  const state = r.result || (r.enabled === false ? "paused" : "");
  const pill = el("span", `state-pill ${ROUTINE_DOT[state] || "idle"}`);
  pill.append(el("span", `cdot ${ROUTINE_DOT[state] || "idle"}`), document.createTextNode(ROUTINE_WORDS[state] ?? "Scheduled"));
  top.append(pill);
  inner.append(top, el("h2", "cd-title", r.name));

  const facts = el("div", "cd-facts");
  if (r.schedule) facts.append(fact("Runs", r.schedule));
  facts.append(fact("Next", state === "paused" ? "Paused" : r.next ? untilLong(msOf(r.next)) : "Not scheduled"));
  facts.append(fact("Last", r.last ? ago(msOf(r.last)) : "No record"));
  if (r.model) facts.append(fact("Model", r.model.replace(/^claude-/, "").replace(/-(\d+)-(\d+)$/, " $1.$2").replace(/^./, (c) => c.toUpperCase())));
  inner.append(facts);

  if (r.summary) {
    const sec = el("div", "cd-sec");
    const stands = el("div", "cd-stands");
    const g = el("span", "glyph-sm");
    g.innerHTML = icon(r.result === "failed" ? "alert" : "check");
    stands.append(g, el("div", "t", r.summary));
    sec.append(el("div", "cd-label", "How the last run went"), stands);
    inner.append(sec);
  }

  if (r.about) {
    const sec = el("div", "cd-sec");
    const about = el("p", `cd-about${r.about.length > 420 ? " clamped" : ""}`, r.about);
    sec.append(el("div", "cd-label", "What it does"), about);
    if (r.about.length > 420) {
      const more = el("button", "cd-more", "Show all");
      more.type = "button";
      more.addEventListener("click", () => { const open = about.classList.toggle("clamped"); setText(more, open ? "Show all" : "Show less"); });
      sec.append(more);
    }
    inner.append(sec);
  }

  if (r.on === "core") {
    const sec = el("div", "cd-sec");
    sec.append(el("div", "cd-label", "Latest output"));
    if (logged?.lines?.length) {
      const pre = el("pre", "cd-log scroller");
      pre.textContent = logged.lines.join("\n");
      sec.append(pre);
      requestAnimationFrame(() => { pre.scrollTop = pre.scrollHeight; });
    } else {
      sec.append(el("div", "cd-loading", logged?.loading ? "Reading it…" : logged?.failed ? "It couldn’t be read just now." : "Nothing written yet."));
    }
    inner.append(sec);
  }
  box.replaceChildren(inner);
}

$("rSearchGlyph").innerHTML = icon("search");
$("rSearch").addEventListener("input", (e) => { routineQuery = e.target.value; renderRoutines(true); });
document.addEventListener("keydown", (e) => {
  if (tab !== "routines" || page) return;
  const inSearch = document.activeElement === $("rSearch");
  if (e.key === "/" && !inSearch && !(e.target instanceof HTMLInputElement)) { e.preventDefault(); $("rSearch").focus(); return; }
  if (e.key === "Escape" && inSearch) { if (routineQuery) { $("rSearch").value = ""; routineQuery = ""; renderRoutines(true); } else $("rSearch").blur(); e.stopPropagation(); return; }
  if (e.key === "Enter" && !routineOpen && routinePick) { e.preventDefault(); openRoutineDetail(routinePick); return; }
  if (routineOpen || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
  const rows = [...$("rList").querySelectorAll(".c-row")];
  if (!rows.length) return;
  e.preventDefault();
  const at = rows.findIndex((x) => x.dataset.id === routinePick);
  const next = rows[Math.max(0, Math.min(rows.length - 1, at + (e.key === "ArrowDown" ? 1 : -1)))];
  if (next) pickRoutine(next.dataset.id, true);
}, true);
setInterval(() => { if (shown.visible && tab === "routines") renderRoutines(); }, 30000);

// ---------------------------------------------------------------- Sunday's own rhythm

// What Sunday looks into on its own between exchanges (rhythm.py on the Pi): its mood heads the
// popup when nothing else needs saying, and Settings shows where its attention goes.
let mind = null;
const ATTENTION = { conversations: "Conversations", sky: "The sky", day: "The day ahead", truck: "The truck",
  sites: "The sites", mail: "The mail", operations: "Operations", self: "Itself" };

function setMind(m) {
  mind = m && typeof m === "object" ? m : null;
  dirty();
}


function tickWork() {
  for (const s of document.querySelectorAll("[data-started]")) {
    s.textContent = Number(s.dataset.ended) ? "Done" : lasted(Date.now() - Number(s.dataset.started));
  }
}
setInterval(tickWork, 1000);

// Sunday's words in the chat are Markdown: lists, bold, italics and code are drawn, never raw HTML
// or images, and a link is shown as text.
const chatMd = window.markdownit ? window.markdownit({ html: false, linkify: false, breaks: true }) : null;
if (chatMd) {
  chatMd.disable(["image"]);
  chatMd.renderer.rules.link_open = () => "<span>";
  chatMd.renderer.rules.link_close = () => "</span>";
}
function markdownBubble(text, cls) {
  const b = el("div", cls);
  if (!chatMd || !window.DOMPurify) { b.textContent = text; return b; }
  b.classList.add("md");
  b.innerHTML = window.DOMPurify.sanitize(chatMd.render(String(text)), {
    ALLOWED_TAGS: ["p", "br", "strong", "b", "em", "i", "code", "pre", "ul", "ol", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "span", "del", "s", "hr"],
    ALLOWED_ATTR: [],
  });
  return b;
}

// The whole dialogue since Sunday opened on this computer, his words on the right.
let threadSize = 0;
function renderThread() {
  const list = [...cards.values()].filter((c) => c.you || (c.reply && !c.filler) || c.state === "thinking")
    .sort((a, b) => a.at - b.at);
  threadSize = list.length;
  const key = list.map((c) => `${c.id}:${c.you}:${c.reply}:${c.state}:${c.filler}`).join("|");
  const thread = $("thread");
  if (thread.dataset.key === key) return;
  thread.dataset.key = key;
  const nearEnd = isNearEnd();
  const out = [];
  let day = "";
  for (const c of list) {
    const d = new Date(c.at).toDateString();
    if (d !== day) { day = d; out.push(el("div", "day", dayOf(c.at))); }
    if (c.you) {
      out.push(el("div", "bubble you", c.you));
      out.push(el("div", "bubble-meta you", (c.ear ? "Heard here · " : "") + timeOf(c.at)));
    }
    const answer = c.reply && !c.filler ? c.reply : !c.finished ? "…" : c.note || "";
    if (answer) {
      const cls = `bubble them${!c.reply || c.filler ? " quiet" : ""}`;
      out.push(c.reply && !c.filler ? markdownBubble(answer, cls) : el("div", cls, answer));
      const label = c.kind === "announce" ? "Announcement" : c.kind === "late" ? "Follow-up" : c.state === "error" ? "Couldn’t answer" : "";
      out.push(el("div", "bubble-meta", [label, c.doneAt ? timeOf(c.doneAt) : ""].filter(Boolean).join(" · ")));
    }
  }
  if (!out.length) {
    const empty = el("div", "empty");
    const m = el("div", "empty-mark");
    m.innerHTML = SUN;
    const asks = el("div", "empty-asks");
    for (const q of ["What’s on my calendar today?", "Is the truck locked?", "What needs me right now?"]) {
      const b = el("button", "pillbtn", q);
      b.type = "button";
      b.addEventListener("click", () => { $("aAskText").value = q; $("aAsk").requestSubmit(); });
      asks.append(b);
    }
    empty.append(m, el("div", "empty-title", "Nothing said yet"), asks);
    out.push(empty);
  }
  thread.replaceChildren(...out);
  if (nearEnd) scrollThread();
}

function isNearEnd() {
  const s = $("homeScroll");
  return s.scrollHeight - s.scrollTop - s.clientHeight < 120;
}

function scrollThread(now) {
  const s = $("homeScroll");
  requestAnimationFrame(() => s.scrollTo({ top: s.scrollHeight, behavior: now ? "auto" : "smooth" }));
}

// ---------------------------------------------------------------- Activity

let jobs = null, jobsError = "", jobsAt = 0, jobsTimer = null;
const activeJobs = () => (jobs?.jobs || []).filter((j) => j.status === "running" || j.status === "queued").length;
function jobsLine() {
  if (!jobs) return "Operations";
  const n = activeJobs();
  return n ? `${plural(n, "operation", "operations")} underway` : "Nothing underway";
}

async function loadJobs() {
  clearTimeout(jobsTimer);
  const r = await pi("jobs");
  if (r.ok && r.data && Array.isArray(r.data.jobs)) { jobs = r.data; jobsError = ""; }
  else jobsError = r.error || r.data?.reason || "The operations didn’t answer.";
  jobsAt = Date.now();
  renderJobs();
  dirty();
  if (tab === "activity" && !page && shown.visible) jobsTimer = setTimeout(loadJobs, JOBS_EVERY_MS);
}

function group(title, children, extra) {
  const g = document.createDocumentFragment();
  const head = el("div", "group-title");
  head.append(el("span", null, title));
  if (extra) head.append(extra);
  const card = el("div", "card");
  card.append(...children);
  g.append(head, card);
  return g;
}

function item({ lead, leadInk, title, text, clip, side, actions, track }) {
  const row = el("div", "item");
  const l = el("span", `lead${leadInk ? " ink" : ""}`);
  l.innerHTML = icon(lead);
  const body = el("div", "body");
  body.append(el("div", "title", title));
  if (text) body.append(el("div", `text${clip ? " clip" : ""}`, text));
  if (track) body.append(el("div", "track"));
  row.append(l, body);
  // The time and the row's buttons share one column at the right, the time level with the title
  // and the buttons under it, so the title and its track keep the row's width.
  const aside = side && actions ? el("div", "aside") : row;
  if (side) {
    const s = el("span", "side-text", side.text || "");
    if (side.started) { s.dataset.started = side.started; s.dataset.ended = 0; }
    aside.append(s);
  }
  if (actions) { const a = el("div", "actions"); a.append(...actions); aside.append(a); }
  if (aside !== row) row.append(aside);
  return row;
}

function renderLiveTasks(running) {
  const box = $("actLive");
  const key = running.map((t) => `${t.id}:${t.label}:${t.status}`).join("|");
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren();
  if (!running.length) return;
  box.append(group("In progress", running.map((t) => item({
    lead: "activity", leadInk: true, title: t.label, text: t.status && t.status !== t.label ? t.status : "", track: true,
    side: { started: t.started },
  }))));
}

function renderJobs() {
  const live = $("actJobs"), done = $("actDone");
  live.replaceChildren();
  done.replaceChildren();
  if (!jobs) {
    live.append(group("Operations", [el("div", "note-line", jobsError || "Loading…")]));
    return;
  }
  const list = jobs.jobs || [];
  const going = list.filter((j) => j.status === "running" || j.status === "queued");
  const finished = list.filter((j) => !(j.status === "running" || j.status === "queued"))
    .sort((a, b) => (toMs(b.ended) || 0) - (toMs(a.ended) || 0));
  const refresh = el("button", "link", jobsError ? "Try again" : `Updated ${ago(jobsAt)}`);
  refresh.type = "button";
  refresh.addEventListener("click", loadJobs);
  live.append(group("Operations", going.length ? going.map((j) => {
    const stop = el("button", "pillbtn", "Stop");
    stop.type = "button";
    stop.addEventListener("click", async () => {
      if (stop.dataset.sure !== "1") { stop.dataset.sure = "1"; stop.textContent = "Stop it?"; stop.classList.add("ink"); setTimeout(() => { stop.dataset.sure = ""; stop.textContent = "Stop"; stop.classList.remove("ink"); }, 4000); return; }
      stop.disabled = true;
      const r = await pi("jobStop", { id: j.id });
      if (!r.ok || r.data?.ok === false) { jobsError = r.data?.reason || r.error || "Sunday couldn’t stop that operation."; }
      loadJobs();
    });
    const started = toMs(j.started) || toMs(j.created);
    return item({
      lead: j.status === "running" ? "activity" : "clock", leadInk: j.status === "running",
      title: j.label || j.asked || "An operation",
      text: [j.status === "queued" ? "Waiting" : "Running", j.where === "mac" ? "on this computer" : "in the Core"].join(" ") + (j.asked && j.asked !== j.label ? ` · “${j.asked}”` : ""),
      track: j.status === "running", side: started ? { started } : null, actions: [stop],
    });
  }) : [el("div", "note-line", "Nothing underway.")], refresh));
  if (jobsError && jobs) live.append(el("div", "note-line", jobsError));
  if (finished.length) {
    done.append(group("Finished", finished.slice(0, 12).map((j) => item({
      lead: j.status === "done" ? "check" : j.status === "stopped" ? "stop" : "alert",
      title: j.label || j.asked || "An operation",
      text: j.error || j.result || (j.status === "stopped" ? "Stopped." : ""), clip: true,
      side: { text: toMs(j.ended) ? ago(toMs(j.ended)) : "" },
    }))));
  }
}

// ---------------------------------------------------------------- Truck

let truck = null, truckAt = 0, truckBusy = null, routine = null, routineError = "";
const TRUCK_ACTIONS = [
  ["start", "Start", "engine", "Start the truck now?"],
  ["stop", "Stop", "stop", "Turn the truck off?"],
  ["lock", "Lock", "lock", ""],
  ["unlock", "Unlock", "unlock", "Unlock the truck?"],
  ["horn", "Horn & lights", "horn", "Sound the horn?"],
  ["status", "Refresh", "refresh", ""],
];

function truckWords(t) {
  if (!t) return { state: "Truck", facts: "" };
  // A read older than a remote start lasts can't say the engine is on now.
  if (t.ignition_on && Date.now() - toMs(t.at) > TRUCK_LIVE_MS) t = { ...t, ignition_on: null };
  const state = t.ignition_on ? "Running" : t.locked === true ? "Locked" : t.locked === false ? "Unlocked" : "Truck";
  const facts = [];
  if (t.ignition_on && t.locked != null) facts.push(t.locked ? "Locked" : "Unlocked");
  if (!t.ignition_on && t.ignition_on != null) facts.push("Off");
  if (t.range_miles != null) facts.push(`${Math.round(t.range_miles)} mi range`);
  if (Array.isArray(t.low_tires) ? t.low_tires.length : t.low_tires) facts.push("Low tire");
  const at = toMs(t.at);
  if (at) facts.push(`last read ${ago(at)}`);
  return { state, facts: facts.join(" · ") };
}

// How old the truck's last report is, short: "3 h", "17 d".
function oldness(t) {
  const h = Number(t?.hours_old);
  if (!Number.isFinite(h) || h < 2) return "";
  return h < 48 ? `${Math.round(h)} hr ago` : `${Math.round(h / 24)} d ago`;
}

function truckLine() {
  const t = truck?.truck;
  if (!t) return "Status";
  const w = truckWords(t);
  const old = oldness(t);
  return old ? `${w.state}, ${old}` : [w.state, t.range_miles != null ? `${Math.round(t.range_miles)} mi` : ""].filter(Boolean).join(" · ");
}

async function loadTruck(force) {
  if (!force && Date.now() - truckAt < TRUCK_FRESH_MS) return;
  truckAt = Date.now();
  const r = await pi("status");
  if (r.ok && r.data) truck = r.data;
  renderTruck();
  dirty();
}

async function loadRoutine() {
  const r = await pi("routine");
  if (r.ok && r.data) { routine = r.data; routineError = ""; }
  else routineError = r.error || "The routine’s status didn’t answer.";
  renderRoutine();
}

let truckResult = null;
const confirming = {};
function renderTruck() {
  const hero = $("truckHero");
  const t = truck?.truck;
  const w = truckWords(t);
  hero.replaceChildren();
  const g = el("div", "big-glyph");
  g.innerHTML = icon(t?.ignition_on ? "engine" : t?.locked === false ? "unlock" : t?.locked ? "lock" : "truck");
  const body = el("div");
  body.append(el("div", "state", t ? w.state : truck ? "No status yet" : "Truck"), el("div", "facts", t ? w.facts : "Sunday hasn’t read the truck yet."));
  if (t?.say) body.append(el("div", "say", t.say));
  hero.append(g, body);

  const box = $("truckButtons");
  box.replaceChildren(...TRUCK_ACTIONS.map(([key, label, glyph, ask]) => {
    const b = el("button", "tile");
    b.type = "button";
    const gl = el("span", "glyphs");
    gl.innerHTML = truckBusy === key ? SPINNER : icon(glyph);
    b.append(gl, el("span", "t1", confirming[key] ? "Tap to confirm" : label));
    b.classList.toggle("confirm", !!confirming[key]);
    b.disabled = !!truckBusy;
    b.title = ask || label;
    b.addEventListener("click", () => truckAction(key, ask));
    return b;
  }));
  const res = $("truckResult");
  res.hidden = !truckResult;
  if (truckResult) {
    res.textContent = truckResult.say;
    res.classList.toggle("bad", !truckResult.ok);
  }
}

async function truckAction(key, ask) {
  if (truckBusy) return;
  if (ask && !confirming[key]) {
    for (const k of Object.keys(confirming)) delete confirming[k];
    confirming[key] = setTimeout(() => { delete confirming[key]; renderTruck(); }, 4000);
    renderTruck();
    return;
  }
  clearTimeout(confirming[key]);
  delete confirming[key];
  truckBusy = key;
  truckResult = null;
  renderTruck();
  const r = await pi("truck", { do: key });
  truckBusy = null;
  if (r.ok && r.data) {
    truckResult = { ok: r.data.ok !== false, say: r.data.say || (r.data.ok ? "Done." : "The truck didn’t answer.") };
    if (r.data.status) { truck = r.data.status; truckAt = Date.now(); }
  } else truckResult = { ok: false, say: r.error || "The truck didn’t answer." };
  renderTruck();
  dirty();
}

const OUTCOME = {
  done: ["check", ""], "test-go": ["check", "Test"], skipped: ["skip", ""], "test-skip": ["skip", "Test"],
  failed: ["alert", ""], error: ["alert", ""],
};

function renderRoutine() {
  const slots = $("truckRoutine"), runs = $("truckRuns");
  slots.replaceChildren();
  runs.replaceChildren();
  if (!routine) {
    if (routineError) slots.append(group("Routine", [el("div", "note-line", routineError)]));
    return;
  }
  if (routine.slots?.length) {
    slots.append(group("Routine", routine.slots.map((s) => {
      const next = toMs(s.next);
      return item({ lead: "clock", title: s.title || s.slot, text: s.detail || "", side: { text: next ? `Next ${new Date(next).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}` : "" } });
    })));
  }
  if (routine.runs?.length) {
    runs.append(group("Recent runs", routine.runs.slice(0, 8).map((r) => {
      const [glyph] = OUTCOME[r.outcome] || (r.outcome ? ["alert"] : ["clock"]);
      const row = item({ lead: glyph, leadInk: r.outcome === "done", title: r.title || "Truck routine", text: r.body || "", clip: true,
        side: { text: toMs(r.finished) ? ago(toMs(r.finished)) : r.day || "" } });
      if (r.test) row.querySelector(".title").append(el("span", "tag", "Test"));
      return row;
    })));
  }
  if (routine.holidays?.length) {
    runs.append(group("Mornings off", routine.holidays.slice(0, 5).map((h) => item({ lead: "skip", title: h.name, side: { text: h.date || "" } }))));
  }
}

// ---------------------------------------------------------------- Settings

let health = null;

async function loadSettings(withHealth) {
  try { settings = { ...settings, ...(await api.settings()) }; } catch (_) {}
  if (withHealth) {
    const r = await pi("health");
    health = r.ok ? r.data : null;
  }
  renderSettings();
  dirty();
}

async function setSetting(key, value) {
  try { settings = { ...settings, ...(await api.set(key, value)) }; } catch (_) {}
  renderSettings();
  dirty();
}

function switchItem({ lead, title, text, on, disabled, onClick }) {
  const b = el("button", "item");
  b.type = "button";
  b.disabled = !!disabled;
  const l = el("span", "lead");
  l.innerHTML = icon(lead);
  const body = el("div", "body");
  body.append(el("div", "title", title));
  if (text) body.append(el("div", "text", text));
  b.append(l, body, el("span", `switch${on ? " on" : ""}`));
  b.addEventListener("click", onClick);
  return b;
}

function kv(k, v) {
  const row = el("div", "kv");
  row.append(el("span", "k", k), el("span", "v", v || "—"));
  return row;
}

function renderSettings() {
  const box = $("settingsBody");
  const scroller = box.parentElement;
  const scroll = scroller.scrollTop;
  box.replaceChildren();
  const mac = el("div", "card-group");
  mac.append(group("This computer", [
    ...(hears() ? [switchItem({ lead: "laptop", title: "Hear its name here", text: "Listens for “Sunday” when no speaker is in reach.", on: settings.ear, onClick: () => setSetting("ear", !settings.ear) })] : []),
    switchItem({ lead: "voice", title: "Live captions", text: "What Sunday hears and says, beside its mark while this is closed.", on: settings.live, onClick: () => setSetting("live", !settings.live) }),
    switchItem({ lead: "expand", title: "Edge glow", text: "A thin light around the screen while Sunday listens.", on: settings.frame, onClick: () => setSetting("frame", !settings.frame) }),
    switchItem({ lead: "power", title: "Start with this computer", on: settings.login, onClick: () => setSetting("login", !settings.login) }),
  ]));
  const voice = el("div", "card-group");
  voice.append(group("Sunday", [
    switchItem({ lead: muted ? "micOff" : "mic", title: "Hearing", text: muted ? "Off. Sunday listens only for “unmute.”" : "On, everywhere Sunday can hear.", on: !muted, disabled: !connected, onClick: () => send({ type: muted ? "unmute" : "mute" }) }),
    switchItem({ lead: "voice", title: "Natural voice", text: elevenlabs ? "Sunday speaks in its natural voice." : "Sunday speaks in its core voice.", on: !!elevenlabs, disabled: !connected || elevenlabs == null, onClick: toggleVoice }),
    switchItem({ lead: "activity", title: "Always listening", text: alwaysOn ? "Talk without its name. Sunday answers what’s meant for it." : "Sunday waits for its name.", on: !!alwaysOn, disabled: !connected || alwaysOn == null, onClick: toggleAlways }),
  ]));
  // Who holds the conversation, one of three; Sunday does the work in every one.
  const talking = el("div", "card-group");
  const talkRow = (mode, lead, title, text) => switchItem({ lead, title, text, on: talkMode === mode, disabled: !connected || talkMode == null, onClick: () => pickTalk(mode) });
  talking.append(group("Conversation", [
    talkRow("local", "core", "Core", "Sunday hears you, answers and speaks on its own."),
    talkRow("grok", "activity", "Realtime", "A realtime voice talks with you while Sunday does the work."),
    talkRow("elevenlabs", "voice", "Natural realtime", "Its natural voice talks with you while Sunday does the work."),
  ]));
  const about = el("div", "card-group");
  const h = health || {};
  const up = Number(h.uptime_s) || 0;
  const devs = deviceList().map((d) => d.name + (d.on ? "" : " (muted)")).join(", ");
  about.append(group("Core", [
    kv("State", connected ? "Online" : unreachableSaid ? "Offline" : "Reaching…"),
    kv("Mood", connected ? mind?.mood || "" : ""),
    kv("Senses", devs || (connected ? "None" : "")),
    kv("Voice", h.tts ? (h.tts.elevenlabs ? "Natural" : "Core") : ""),
    kv("Awake for", up ? (up > 86400 ? `${Math.floor(up / 86400)} d ${Math.floor(up / 3600) % 24} h` : `${Math.floor(up / 3600)} h ${Math.floor(up / 60) % 60} min`) : ""),
    kv("Version", settings.version || ""),
  ]));
  // What Sunday pays attention to on its own, as it stands: each pursuit's pull, which his
  // reactions and what it keeps finding move over time.
  const attention = el("div", "card-group");
  const pulls = Object.entries(mind?.attention || {}).filter(([k]) => ATTENTION[k]);
  if (pulls.length) {
    const top = Math.max(...pulls.map(([, v]) => v), 1);
    attention.append(group("Its attention", pulls.sort((a, b) => b[1] - a[1]).map(([k, v]) => {
      const row = el("div", "kv meter");
      const bar = el("span", "meter-bar");
      const fill = el("i");
      fill.style.width = `${Math.max(6, Math.round((v / top) * 100))}%`;
      bar.append(fill);
      row.append(el("span", "k", ATTENTION[k]), bar);
      return row;
    })), el("div", "note-line", "Shifts with what it keeps finding and how you react to its thoughts."));
  }
  const quit = el("div", "card-group");
  const q = el("button", "pillbtn", "Quit on this computer");
  q.type = "button";
  q.addEventListener("click", () => api.quit());
  quit.append(q);
  box.append(mac, voice, talking, about, attention, quit);
  scroller.scrollTop = scroll;
}

// ---------------------------------------------------------------- the details of an answer

// The detail of an answer (tables, steps, code, charts) opens over the popup as Details, the popup
// widening for it, drawn by canvas.html in a view main.js lays over the slot here.
let detailsShown = null;            // { id, title } while details are up
let lastDetails = null;

function onCanvas(e) { api.canvas(e); }

api.onCanvasOpen(({ id, open, title }) => {
  if (open) { detailsShown = { id, title: title || "Details" }; lastDetails = detailsShown; }
  else if (detailsShown?.id === id) detailsShown = null;
  document.querySelector('.view[data-view="details"]').classList.toggle("has-details", !!detailsShown);
  if (open) showTab("details");
  else if (page === "details") { page = null; placePage(); }
  reportDetails();
  dirty();
});
api.onCanvasReport((r) => send({ type: "canvas_state", id: r.id, machine, shown: r.shown, why: r.why, reopened: !!r.reopened }));
api.onCanvasClosedHere((r) => send({ type: "canvas_closed", id: r.id, by: r.by }));
api.onOpenTab((t) => showTab(t));

function reportDetails() {
  const slot = $("detailsSlot");
  const on = shown.visible && page === "details" && !!detailsShown;
  if (!on) { api.detailsRect(null); return; }
  requestAnimationFrame(() => {
    const r = slot.getBoundingClientRect();
    api.detailsRect({ x: Math.round(r.left), y: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) });
  });
}
new ResizeObserver(reportDetails).observe($("detailsSlot"));
window.addEventListener("resize", reportDetails);

// ---------------------------------------------------------------- keys

for (const ev of ["pointerdown", "keydown"]) document.addEventListener(ev, () => api.touched(), { capture: true, passive: true });

// Cmd (Ctrl on Windows) and a number for the tabs, comma for the settings, Escape for back and,
// at the top, for closing the popup.
document.addEventListener("keydown", (e) => {
  const mod = e.metaKey || e.ctrlKey;
  if (mod && /^[1-5]$/.test(e.key)) { e.preventDefault(); showTab(TABS[Number(e.key) - 1][0]); return; }
  if (mod && e.key === ",") { e.preventDefault(); showTab("settings"); return; }
  if (e.key === "Escape") { e.preventDefault(); back(); }
});

// ---------------------------------------------------------------- start

(async () => {
  showTab("home");
  await loadSettings(false);
  renderTruck();
  renderJobs();
  render();
  connect();
  setTimeout(() => loadJobs(), 3000);
})();
