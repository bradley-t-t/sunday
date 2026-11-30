"use strict";
// Sunday on the Mac. This page is the window that drops from Sunday's mark in the menu bar, and the
// app that window grows into: the menu is the exchange now, what Sunday is looking into on its
// own, a field to ask in words, the switches, every conversation running on his machines (the
// Claude sessions, never named as such), the work in progress and the last few answers; the app
// adds the whole dialogue, the details of an answer, the operations (background jobs), the truck
// and the settings. The words on screen stay general on purpose: the Pi is the Core, Claude
// sessions are conversations, computers are this computer, the laptop or the desktop, and no
// service or model is ever named. It owns the connection to Sunday
// and keeps running while the window is hidden, so the menu bar mark and the live caption under it
// always know what Sunday is doing. main.js and menubar.js place the window; this page asks them.

const api = window.sunday;
const $ = (id) => document.getElementById(id);

const MAX_CARDS = 60;
const STATUS_MIN_MS = 700;          // a status line stays this long before the next replaces it
const ANSWER_LINGER_MS = 45000;     // an answer stays in the menu's "now" this long
const CAPTION_LINGER_MS = 9000;     // and in the live caption under the menu bar this long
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
  sky: '<path d="M7 18h9.5a3.5 3.5 0 0 0 .4-7A5 5 0 0 0 7.3 10.1 4 4 0 0 0 7 18Z"/>',
  day: '<rect x="4" y="5.5" width="16" height="14.5" rx="3"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>',
  sites: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.6 2.6 3.6 5.4 3.6 8.5s-1 5.9-3.6 8.5c-2.6-2.6-3.6-5.4-3.6-8.5s1-5.9 3.6-8.5Z"/>',
  mail: '<rect x="3.5" y="6" width="17" height="12.5" rx="2.5"/><path d="m4.5 7.5 7.5 6 7.5-6"/>',
  core: '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7.5"/>',
  rest: '<path d="M19 14.5A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.5Z"/>',
  plus: '<path d="M12 6.5v11M6.5 12h11"/>',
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
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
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
let devices = null;

function setMuted(on) { muted = !!on; dirty(); }
function setVoice(on) { elevenlabs = !!on; api.voice(elevenlabs); dirty(); }
function toggleVoice() { if (elevenlabs != null) send({ type: "voice", elevenlabs: !elevenlabs }); }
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
  if (e.type === "hello") { reconcile(e); setMuted(e.muted); setVoice(e.elevenlabs); api.light(!!e.light); return; }
  if (e.type === "sync") { reconcile(e); return; }
  if (e.type === "light") { api.light(!!e.on); return; }
  if (e.type === "voice") { setVoice(e.elevenlabs); return; }
  if (e.type === "mute") { setMuted(e.muted); return; }
  // "Sunday, overlay on" opens the menu here, and off closes the window.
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

// ---------------------------------------------------------------- the window: menu or app

let mode = "menu";
let tab = "home";
const shown = { visible: false };
let settings = { ear: true, live: true, frame: true, login: true, version: "" };

const TABS = [
  ["home", "Home", "home"],
  ["conversations", "Conversations", "chat"],
  ["details", "Details", "doc"],
  ["activity", "Activity", "activity"],
  ["truck", "Truck", "truck"],
  ["settings", "Settings", "gear"],
];

function openApp(to) { api.expand(to || tab); }

api.onMode(({ mode: m, tab: t, arriving }) => {
  const was = mode;
  mode = m === "app" ? "app" : "menu";
  if (t) showTab(t);
  document.body.classList.remove("leaving");
  document.body.classList.toggle("mode-app", mode === "app");
  document.body.classList.toggle("mode-menu", mode === "menu");
  if (arriving !== false && was !== mode) {
    document.body.classList.remove("arriving");
    void document.body.offsetWidth;
    document.body.classList.add("arriving");
  }
  render();
  sizeMenu();
  reportDetails();
  if (mode === "app") refreshTab();
});

api.onLeaving?.(() => document.body.classList.add("leaving"));

api.onShown((visible) => {
  shown.visible = !!visible;
  reportOverlay();
  if (visible) {
    if (mode === "menu") {
      loadTruck(false);
      if (Date.now() - jobsAt > 30000) loadJobs();
      $("mAskText").focus();
    } else refreshTab();
  }
  render();
});

function showTab(t) {
  if (!TABS.some(([k]) => k === t)) t = "home";
  tab = t;
  for (const v of document.querySelectorAll(".view")) v.classList.toggle("on", v.dataset.view === t);
  for (const b of document.querySelectorAll(".nav button")) b.classList.toggle("on", b.dataset.tab === t);
  const title = TABS.find(([k]) => k === t)[1];
  setText($("aTitle"), title);
  reportDetails();
  if (t === "home") scrollThread(true);
}

function refreshTab() {
  if (tab === "activity") loadJobs();
  if (tab === "truck") { loadTruck(true); loadRoutine(); }
  if (tab === "settings") loadSettings(true);
}

// The menu is as tall as what is in it.
function sizeMenu() {
  if (mode !== "menu") return;
  api.size(Math.ceil($("menu").getBoundingClientRect().height));
}
new ResizeObserver(sizeMenu).observe($("menu"));

// ---------------------------------------------------------------- building the static parts

$("mMark").innerHTML = SUN;
$("aMark").innerHTML = SUN;
$("mExpand").innerHTML = icon("expand", "sm");
$("aCollapse").innerHTML = icon("collapse", "sm");
$("aClose").innerHTML = icon("close", "sm");
$("mSettings").innerHTML = icon("gear");
$("mQuit").innerHTML = icon("power");
for (const f of document.querySelectorAll(".send")) f.innerHTML = icon("send", "sm") + SPINNER;
$("detailsEmpty").querySelector(".empty-mark").innerHTML = SUN;

$("mExpand").addEventListener("click", () => openApp("home"));
$("aCollapse").addEventListener("click", () => api.collapse());
$("aClose").addEventListener("click", () => api.hide());
$("mSettings").addEventListener("click", () => openApp("settings"));
$("mQuit").addEventListener("click", () => api.quit());
for (const b of document.querySelectorAll("[data-open]")) b.addEventListener("click", () => openApp(b.dataset.open));

const nav = $("nav");
for (const [key, label, ic] of TABS) {
  const b = el("button");
  b.type = "button";
  b.dataset.tab = key;
  b.innerHTML = icon(ic);
  const nd = el("span", "ndot");
  nd.hidden = true;
  b.append(el("span", "label", label), nd, el("span", "count"));
  b.addEventListener("click", () => { showTab(key); refreshTab(); });
  nav.append(b);
}

// The switches, Control Center style: three in the menu, four in the app's rail.
const tiles = [];
function tile(box, key, glyph, onClick) {
  const b = el("button", "tile");
  b.type = "button";
  const g = el("span", "glyphs");
  g.innerHTML = icon(glyph);
  const words = el("span", "words");
  words.append(el("span", "t1"), el("span", "t2"));
  b.append(g, words);
  b.addEventListener("click", () => { if (!b.disabled) onClick(); });
  box.append(b);
  tiles.push({ key, b, g, t1: b.querySelector(".t1"), t2: b.querySelector(".t2"), glyph });
}
for (const box of [$("mTiles"), $("aTiles")]) {
  tile(box, "mic", "mic", () => send({ type: muted ? "unmute" : "mute" }));
  tile(box, "voice", "voice", toggleVoice);
  tile(box, "ear", "laptop", () => setSetting("ear", !settings.ear));
  if (box.id === "aTiles") tile(box, "stop", "stop", stopTalking);
}

function setTile(key, { on, t1, t2, disabled, glyph }) {
  for (const t of tiles.filter((x) => x.key === key)) {
    t.b.classList.toggle("on", !!on);
    t.b.disabled = !!disabled;
    t.b.setAttribute("aria-pressed", on ? "true" : "false");
    setText(t.t1, t1);
    setText(t.t2, t2);
    t.b.title = `${t1}: ${t2}`;
    if (glyph && glyph !== t.glyph) { t.glyph = glyph; t.g.innerHTML = icon(glyph); }
  }
}

// Stop, beside the voice state while Sunday is talking or working.
for (const id of ["mStop", "aStop"]) $(id).addEventListener("click", () => stopTalking());

// The menu's ways into the app: the truck and the activity.
const links = {};
for (const [key, glyph, label, to] of [["truck", "truck", "Truck", "truck"], ["activity", "activity", "Activity", "activity"]]) {
  const b = el("button", "row");
  b.type = "button";
  const g = el("span", "glyph-sm");
  g.innerHTML = icon(glyph);
  const what = el("span", "what");
  what.append(el("b", null, label));
  const sub = el("span", "sub2");
  const chev = el("span", "chev");
  chev.innerHTML = icon("chev");
  b.append(g, what, sub, chev);
  b.addEventListener("click", () => openApp(to));
  $("mLinks").append(b);
  links[key] = sub;
}
$("aChatsAll").addEventListener("click", () => { showTab("conversations"); refreshTab(); });
$("aWorkAll").addEventListener("click", () => { showTab("activity"); refreshTab(); });
$("aTruckAll").addEventListener("click", () => { showTab("truck"); refreshTab(); });
$("aJobsAll").addEventListener("click", () => { showTab("activity"); refreshTab(); });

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
wireAsk($("mAsk"), $("mAskText"), $("mAskNote"));
wireAsk($("aAsk"), $("aAskText"), $("aAskNote"));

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
  for (const id of ["mMark", "aMark"]) {
    $(id).classList.toggle("live", ["listening", "thinking", "speaking"].includes(state.kind));
    $(id).classList.toggle("offline", state.kind === "offline");
  }
  setText($("mSub"), statusLine());
  setText($("aSub"), statusLine());
  renderNow("m", view, state);
  renderNow("a", view, state);
  // In the app the conversation says what's been said: the big card shows only what's live.
  $("aNow").hidden = state.kind === "idle";

  const running = visibleTasks().filter((t) => !t.ended);
  setTile("mic", { on: !muted, t1: "Microphone", t2: muted ? "Off" : "On", glyph: muted ? "micOff" : "mic", disabled: !connected });
  setTile("voice", { on: !!elevenlabs, t1: "Voice", t2: elevenlabs == null ? "—" : elevenlabs ? "Natural" : "Core", disabled: !connected || elevenlabs == null });
  setTile("ear", { on: !!settings.ear, t1: "This computer", t2: settings.ear ? "Listening" : "Not listening" });
  const talking = ["speaking", "thinking"].includes(state.kind);
  setTile("stop", { on: false, t1: "Stop", t2: talking ? "Quiet now" : "Nothing playing", disabled: !connected || !talking });
  for (const id of ["mStop", "aStop"]) $(id).hidden = !connected || !talking;
  const busy = running.length + activeJobs();
  setText(links.truck, truckLine());
  setText(links.activity, running.length ? plural(running.length, "thing", "things") + " in progress" : jobsLine());

  const waiting = chats.filter((c) => c.status === "waiting").length;
  for (const b of nav.querySelectorAll("button")) {
    const count = b.dataset.tab === "activity" ? busy : b.dataset.tab === "conversations" ? chats.length : 0;
    setText(b.querySelector(".count"), count ? String(count) : "");
    b.querySelector(".ndot").hidden = !(b.dataset.tab === "conversations" && waiting);
  }

  renderWork(running);
  renderChats();
  renderMind();
  renderTruckGlance();
  setText($("threadCount"), threadSize ? plural(threadSize, "message", "messages") : "");
  renderEarlier(state);
  renderDevices();
  renderThread();
  renderLiveTasks(running);
  const sKey = `${muted}:${elevenlabs}:${connected}:${unreachableSaid}:${JSON.stringify(deviceList())}:${mind?.mood}:${JSON.stringify(mind?.attention || {})}`;
  if (mode === "app" && tab === "settings" && sKey !== settingsKey) { settingsKey = sKey; renderSettings(); }

  // The menu bar mark moves with the voice; the caption under it follows an exchange he started.
  const trayKind = state.kind === "answered" || state.kind === "error" ? "idle" : state.kind;
  if (trayKind !== lastTray) { lastTray = trayKind; api.tray(trayKind); }
  const caption = captionFor();
  const key = JSON.stringify(caption);
  if (key !== lastCaption) { lastCaption = key; api.live(caption); }
  sizeMenu();
}

// The caption under the menu bar: only for an exchange he started, never an announcement.
const EXCHANGE = new Set(["listening", "thinking", "speaking", "answered", "error"]);
function captionFor() {
  const state = liveState(CAPTION_LINGER_MS);
  if (!EXCHANGE.has(state.kind) || !state.card || state.card.kind === "announce" || state.card.kind === "late") return null;
  const view = describe(state);
  const step = view.steps?.length ? view.steps[view.steps.length - 1] : "";
  return { label: view.label, on: !!view.on, look: view.look, glyph: view.glyph || "", asked: step || view.asked || "",
    step: !!step, said: view.said || "", partial: !!view.partial, quiet: !!view.quiet, at: timeOf(state.card.at) };
}

function renderWork() {
  const list = visibleTasks().slice(0, 4);
  $("mWork").hidden = !list.length;
  $("aWorkBlock").hidden = !list.length;
  const key = list.map((t) => `${t.id}:${t.label}:${t.status}:${!!t.ended}`).join("|");
  for (const rows of [$("mWorkRows"), $("aWorkRows")]) {
    if (rows.dataset.key === key) continue;
    rows.dataset.key = key;
    rows.replaceChildren(...list.map((t) => {
      const wrap = el("div", "task-row");
      const row = el("div", "row");
      const time = el("span", "sub2");
      time.dataset.started = t.started;
      time.dataset.ended = t.ended;
      row.append(el("span", t.ended ? "dot hollow" : "dot"), el("span", "what", t.status && t.status !== t.label ? `${t.label} — ${t.status}` : t.label), time);
      wrap.append(row);
      if (!t.ended) wrap.append(el("div", "track"));
      return wrap;
    }));
  }
  tickWork();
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

function chatSince(c) {
  if (!c.since) return CHAT_WORDS[c.status] || "";
  const t = span(c.since);
  return { waiting: `Waiting on you for ${t}`, working: `In progress for ${t}`, error: `Stopped ${t} ago`, idle: `At rest for ${t}` }[c.status] || "";
}

function chatRow(c) {
  const row = el("div", "row chat-row");
  row.title = `${c.title}: ${chatSince(c)}`;
  const dot = el("span", `cdot ${c.status}`);
  dot.setAttribute("aria-hidden", "true");
  row.append(dot, el("span", "what", c.title), el("span", `state ${c.status}`, CHAT_WORDS[c.status] || ""));
  return row;
}

// One conversation on the Conversations page: its state, its name, and how long it has been so.
function chatCard(c) {
  const card = el("div", `chat-card ${c.status}`);
  const head = el("div", "head");
  head.append(el("span", `cdot ${c.status}`), el("span", null, CHAT_WORDS[c.status] || ""),
    el("span", "age", c.at ? `Active ${ago(c.at)}` : ""));
  card.append(head, el("div", "title", c.title), el("div", "sub3", chatSince(c)));
  return card;
}

function renderChats() {
  const key = JSON.stringify(chats.map((c) => [c.id, c.title, c.status])) + connected;
  const none = () => el("div", "none", connected ? "No conversations open." : "The conversations come back with the Core.");
  // The menu: the first six, and how many in all.
  const menuBox = $("mChats");
  if (menuBox.dataset.key !== key) {
    menuBox.dataset.key = key;
    $("mChatsGroup").hidden = !chats.length;
    menuBox.replaceChildren(...chats.slice(0, 6).map((c) => chatRow(c)));
    setText($("mChatsCount"), chats.length > 6 ? `All ${chats.length}` : chats.length ? String(chats.length) : "");
  }
  // The rail: up to ten.
  const rail = $("aChats");
  if (rail.dataset.key !== key) {
    rail.dataset.key = key;
    rail.replaceChildren(...(chats.length ? chats.slice(0, 10).map((c) => chatRow(c)) : [none()]));
    setText($("aChatsAll"), chats.length > 10 ? `All ${chats.length}` : "All");
  }
  // The Conversations page: a count of each state, then each one with how long it's been so.
  const page = $("chatsList");
  const pageKey = key + Math.floor(Date.now() / 30000);
  if (page.dataset.key !== pageKey) {
    page.dataset.key = pageKey;
    page.replaceChildren(...(chats.length ? chats.map(chatCard) : [none()]));
    const sum = $("chatsSummary");
    sum.replaceChildren(...["waiting", "working", "error", "idle"].map((st) => {
      const b = el("div", "stat");
      const words = el("div");
      words.append(el("div", "n", String(chats.filter((c) => c.status === st).length)), el("div", "l", CHAT_WORDS[st]));
      b.append(el("span", `cdot ${st}`), words);
      return b;
    }));
  }
}
setInterval(() => { if (mode === "app" && tab === "conversations") renderChats(); }, 30000);

// ---------------------------------------------------------------- Sunday's own rhythm

// What Sunday looks into on its own between exchanges, and what it came away with (rhythm.py on
// the Pi): the menu shows the pursuit under way or the last thought, the rail the last few, each
// answerable "more" or "less", which shifts what Sunday attends to from then on.
let mind = null;
const MIND_GLYPH = { conversations: "chat", sky: "sky", day: "day", truck: "truck", sites: "sites", mail: "mail",
  operations: "activity", self: "core", rest: "rest" };
const MIND_FRESH_MS = 6 * 3600 * 1000;
const ATTENTION = { conversations: "Conversations", sky: "The sky", day: "The day ahead", truck: "The truck",
  sites: "The sites", mail: "The mail", operations: "Operations", self: "Itself" };

function setMind(m) {
  mind = m && typeof m === "object" ? m : null;
  dirty();
}

function react(t, how) {
  if (!t || !connected) return;
  t.reaction = how;
  send({ type: "react", id: t.id, how });
  for (const id of ["mMind", "aMind"]) $(id).dataset.key = "";
  dirty();
}

function reactButtons(t) {
  const box = el("span", "react");
  for (const [how, glyph, label] of [["more", "plus", "More like this"], ["less", "minus", "Less like this"]]) {
    const b = el("button", `react-btn${t.reaction === how ? " on" : ""}`);
    b.type = "button";
    b.title = label;
    b.setAttribute("aria-label", label);
    b.setAttribute("aria-pressed", String(t.reaction === how));
    b.innerHTML = icon(glyph);
    b.addEventListener("click", (ev) => { ev.stopPropagation(); react(t, how); });
    box.append(b);
  }
  return box;
}

function thoughtRow(t, menu) {
  const row = el("div", `row thought${t.notable ? " notable" : ""}${menu ? " solo" : ""}${t.open ? " opens" : ""}`);
  if (t.open) row.addEventListener("click", () => openApp(t.open));
  const g = el("span", "glyph-sm");
  g.innerHTML = icon(MIND_GLYPH[t.kind] || "core");
  const body = el("span", "what");
  body.append(el("span", "said", t.said), el("span", "when", ago(t.at)));
  row.title = t.said;
  row.append(g, body, reactButtons(t));
  return row;
}

function doingRow(doing) {
  const row = el("div", "row thought doing");
  const dot = el("span", "pulse");
  dot.setAttribute("aria-hidden", "true");
  row.append(dot, el("span", "what", `${doing}…`));
  return row;
}

function renderMind() {
  const lately = Array.isArray(mind?.lately) ? mind.lately.filter((t) => t && t.id) : [];
  const doing = connected && mind?.doing ? mind.doing : "";
  const key = JSON.stringify([doing, lately.map((t) => [t.id, t.reaction]), connected, Math.floor(Date.now() / 60000)]);
  // The menu: the pursuit under way, else the last thought while it's still fresh.
  const m = $("mMind");
  if (m.dataset.key !== key) {
    m.dataset.key = key;
    const last = lately[0] && Date.now() - lately[0].at < MIND_FRESH_MS ? lately[0] : null;
    m.hidden = !connected || !(doing || last);
    m.replaceChildren(...(doing ? [doingRow(doing)] : last ? [thoughtRow(last, true)] : []));
  }
  // The rail: what it's doing, then the last five thoughts.
  const a = $("aMind");
  if (a.dataset.key !== key) {
    a.dataset.key = key;
    const rows = [...(doing ? [doingRow(doing)] : []), ...lately.slice(0, doing ? 4 : 5).map((t) => thoughtRow(t))];
    $("aMindBlock").hidden = !connected || !rows.length;
    a.replaceChildren(...rows);
    setText($("aMood"), mind?.mood || "");
  }
}
setInterval(() => { if (shown.visible) renderMind(); }, 60000);

function tickWork() {
  for (const s of document.querySelectorAll("[data-started]")) {
    s.textContent = Number(s.dataset.ended) ? "Done" : lasted(Date.now() - Number(s.dataset.started));
  }
}
setInterval(tickWork, 1000);

function renderEarlier(state) {
  const showing = state.kind === "idle" ? null : state.card;
  const done = [...cards.values()]
    .filter((c) => c.finished && !c.audible && c.reply && !c.filler && c !== showing)
    .sort((a, b) => b.at - a.at).slice(0, 3);
  $("mEarlier").hidden = !done.length;
  const rows = $("mEarlierRows");
  const key = done.map((c) => `${c.id}:${c.reply}`).join("|");
  if (rows.dataset.key === key) return;
  rows.dataset.key = key;
  rows.replaceChildren(...done.map((c) => {
    const b = el("button", "row");
    b.type = "button";
    b.title = c.reply;
    const chev = el("span", "chev");
    chev.innerHTML = icon("chev");
    b.append(el("span", "when", timeOf(c.at)), el("span", "what", c.reply), chev);
    b.addEventListener("click", () => openApp("home"));
    return b;
  }));
}

function renderDevices() {
  const list = deviceList();
  const key = JSON.stringify(list) + connected + unreachableSaid;
  const shownList = connected ? list : [{ name: unreachableSaid ? "Core offline" : "Reaching the Core", on: false }];
  for (const box of [$("mDevices"), $("aDevices")]) {
    if (box.dataset.key === key) continue;
    box.dataset.key = key;
    box.replaceChildren(...shownList.map((d) => {
      const s = el("span", `device${d.on ? "" : " off"}`);
      s.title = d.note ? `${d.name}: ${d.note}` : `${d.name}: connected`;
      s.append(el("span", "dot"), document.createTextNode(d.name));
      return s;
    }));
  }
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
      out.push(el("div", `bubble them${!c.reply || c.filler ? " quiet" : ""}`, answer));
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
    empty.append(m, el("div", "empty-title", "Ask Sunday anything"),
      el("div", "empty-text", "Say “Sunday” out loud, or type below. Answers typed here show here and aren’t said in the house."), asks);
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
  if (mode === "app" && tab === "activity" && shown.visible) jobsTimer = setTimeout(loadJobs, JOBS_EVERY_MS);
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
  if (side) {
    const s = el("span", "side-text", side.text || "");
    if (side.started) { s.dataset.started = side.started; s.dataset.ended = 0; }
    row.append(s);
  }
  if (actions) { const a = el("div", "actions"); a.append(...actions); row.append(a); }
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

// The jobs at a glance in Home's rail: what's running, then the last few that finished.
function renderJobsGlance() {
  const box = $("aJobs");
  const list = jobs?.jobs || [];
  const going = list.filter((j) => j.status === "running" || j.status === "queued");
  const finished = list.filter((j) => !(j.status === "running" || j.status === "queued"))
    .sort((a, b) => (toMs(b.ended) || 0) - (toMs(a.ended) || 0)).slice(0, Math.max(0, 4 - going.length));
  const rows = [...going, ...finished].map((j) => {
    const r = el("div", "row");
    const g = el("span", `glyph-sm${j.status === "running" ? " ink" : ""}`);
    g.innerHTML = icon(j.status === "running" ? "activity" : j.status === "queued" ? "clock" : j.status === "done" ? "check" : j.status === "stopped" ? "stop" : "alert");
    const time = el("span", "sub2");
    const started = toMs(j.started) || toMs(j.created);
    if (j.status === "running" && started) { time.dataset.started = started; time.dataset.ended = 0; }
    else time.textContent = j.status === "queued" ? "Waiting" : toMs(j.ended) ? ago(toMs(j.ended)) : "";
    r.title = j.label || j.asked || "";
    r.append(g, el("span", "what", j.label || j.asked || "An operation"), time);
    return r;
  });
  box.replaceChildren(...(rows.length ? rows : [el("div", "none", jobs ? "No operations underway." : jobsError || "Loading…")]));
  tickWork();
}

function renderJobs() {
  renderJobsGlance();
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
  return h < 48 ? `${Math.round(h)} h ago` : `${Math.round(h / 24)} d ago`;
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
  renderTruckGlance();
  const res = $("truckResult");
  res.hidden = !truckResult;
  if (truckResult) {
    res.textContent = truckResult.say;
    res.classList.toggle("bad", !truckResult.ok);
  }
}

// The truck at a glance in Home's rail: its state and the three things he does most.
function renderTruckGlance() {
  const box = $("aTruck");
  const t = truck?.truck;
  const w = truckWords(t);
  const key = JSON.stringify([w, t?.ignition_on, t?.locked, truckBusy, Object.keys(confirming), oldness(t)]);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  const top = el("div", "top");
  const disc = el("span", "disc");
  disc.innerHTML = icon(t?.ignition_on ? "engine" : t?.locked === false ? "unlock" : t?.locked ? "lock" : "truck");
  const words = el("div");
  const old = oldness(t);
  words.append(el("div", "state", t ? w.state : "Truck"),
    el("div", "facts", t ? (old ? `Last heard from ${old}` : w.facts) : truck ? "No status yet" : "Reading the truck…"));
  top.append(disc, words);
  const acts = el("div", "acts");
  for (const [k, label, , ask] of TRUCK_ACTIONS.filter(([k]) => ["start", "lock", "unlock"].includes(k))) {
    const b = el("button", `pillbtn${confirming[k] ? " confirm" : ""}`, truckBusy === k ? "…" : confirming[k] ? "Sure?" : label);
    b.type = "button";
    b.disabled = !!truckBusy;
    b.title = ask || label;
    b.addEventListener("click", () => truckAction(k, ask));
    acts.append(b);
  }
  box.replaceChildren(top, acts);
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
    switchItem({ lead: "laptop", title: "Hear its name here", text: "Listens for “Sunday” when no speaker is in reach.", on: settings.ear, onClick: () => setSetting("ear", !settings.ear) }),
    switchItem({ lead: "voice", title: "Live captions", text: "What Sunday hears and says, just under the menu bar.", on: settings.live, onClick: () => setSetting("live", !settings.live) }),
    switchItem({ lead: "expand", title: "Edge glow", text: "A thin light around the screen while Sunday listens.", on: settings.frame, onClick: () => setSetting("frame", !settings.frame) }),
    switchItem({ lead: "power", title: "Start with this computer", on: settings.login, onClick: () => setSetting("login", !settings.login) }),
  ]));
  const voice = el("div", "card-group");
  voice.append(group("Sunday", [
    switchItem({ lead: muted ? "micOff" : "mic", title: "Hearing", text: muted ? "Off. Sunday listens only for “unmute.”" : "On, everywhere Sunday can hear.", on: !muted, disabled: !connected, onClick: () => send({ type: muted ? "unmute" : "mute" }) }),
    switchItem({ lead: "voice", title: "Natural voice", text: elevenlabs ? "Sunday speaks in its natural voice." : "Sunday speaks in its core voice.", on: !!elevenlabs, disabled: !connected || elevenlabs == null, onClick: toggleVoice }),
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
  const left = el("div", "col"), right = el("div", "col");
  left.append(mac, voice);
  right.append(about, attention, quit);
  box.append(left, right);
  scroller.scrollTop = scroll;
}

// ---------------------------------------------------------------- the details of an answer

// The detail of an answer (tables, steps, code, charts) opens in the app's Details, drawn by the
// same page the Windows overlay uses, in a view main.js lays over the slot here.
let detailsShown = null;            // { id, title } while details are up
let lastDetails = null;

function onCanvas(e) { api.canvas(e); }

api.onCanvasOpen(({ id, open, title }) => {
  if (open) { detailsShown = { id, title: title || "Details" }; lastDetails = detailsShown; }
  else if (detailsShown?.id === id) detailsShown = null;
  document.querySelector('.view[data-view="details"]').classList.toggle("has-details", !!detailsShown);
  if (tab === "details") showTab("details");
  reportDetails();
  dirty();
});
api.onCanvasReport((r) => send({ type: "canvas_state", id: r.id, machine, shown: r.shown, why: r.why, reopened: !!r.reopened }));
api.onCanvasClosedHere((r) => send({ type: "canvas_closed", id: r.id, by: r.by }));
api.onOpenTab((t) => showTab(t));

function reportDetails() {
  const slot = $("detailsSlot");
  const on = mode === "app" && tab === "details" && !!detailsShown;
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

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (mode === "menu") api.hide();
    else if (tab === "details" && detailsShown) api.detailsClose();
    return;
  }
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
