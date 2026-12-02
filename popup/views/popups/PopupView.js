"use strict";
// Sunday's popup on the Mac and Windows (PopupView.html): the tabs Now, Conversations, Routines,
// Operations and Truck, with the dialogue, the settings and the details of an answer pushed over
// them. It owns the connection to the voice server's /events and keeps running while hidden, so
// the mark and the live caption by it always know what Sunday is doing; main.js and MenuBarService.js
// place the windows. The words on screen stay general on purpose: the Pi is the Core, Claude
// sessions are conversations, computers are this computer, the laptop or the desktop, and no
// service or model is ever named.

const api = window.sunday;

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

// Sunday's mark: a solid sun with eight short rounded rays.
const SUN = `<svg class="sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.6" fill="currentColor"/><g stroke="currentColor" stroke-width="2" stroke-linecap="round">${
  Array.from({ length: 8 }, (_, i) => `<path d="M12 2.4v2.2" transform="rotate(${i * 45} 12 12)"/>`).join("")
}</g></svg>`;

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

// A card he never said to Sunday (no final words, no reply) leaves instead of finishing.
// Ids dropped that way, so a late partial can't bring the words back (kept small).
const dropped = new Set();
function dropUnheard(card) {
  if (!card || card.heard || card.reply) return false;
  cards.delete(card.id);
  dropped.add(card.id);
  if (dropped.size > 50) dropped.delete(dropped.values().next().value);
  if (current === card) current = null;
  dirty();
  return true;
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

const runningTasks = () => visibleTasks().filter((t) => !t.ended);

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
let talkMode = null;   // who holds the conversation: "local", "grok" or "elevenlabs" (server/services/talk_modes/TalkModeService.py)
let alwaysOn = null;   // whether Sunday listens all the time, without its name (server/services/talk_modes/TalkModeService.py Always)
let devices = null;

function setMuted(on) { muted = !!on; dirty(); }
function setVoice(on) { elevenlabs = !!on; dirty(); }
function toggleVoice() { if (elevenlabs != null) send({ type: "voice", elevenlabs: !elevenlabs }); }
function setTalk(mode) { talkMode = mode || null; dirty(); }
function pickTalk(mode) { if (talkMode != null && mode !== talkMode) send({ type: "talk", mode }); }
function setAlways(on) { alwaysOn = on == null ? null : !!on; dirty(); }
function toggleAlways() { if (alwaysOn != null) send({ type: "always", on: !alwaysOn }); }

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
    list.push({ name: cubes.length > 1 ? `Speaker ${i + 1}` : "Speaker", on: !off });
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
    for (const card of [...cards.values()]) {
      if (now - card.touched < SETTLE_MS || alive.has(card.id)) continue;
      if (!card.finished && dropUnheard(card)) continue;
      if (!card.finished) finish(card, card.endState === "idle" ? null : card.endState);
      if (card.audible && !playing.has(card.id)) { card.audible = false; setState(card, card.endState); }
    }
  }
  dirty();
}

function letGoOfEverything() {
  for (const id of [...tasks.keys()]) endTask(id);
  for (const card of [...cards.values()]) {
    if (!card.finished && dropUnheard(card)) continue;
    if (!card.finished) finish(card, card.endState === "idle" ? null : card.endState);
    if (card.audible) { card.audible = false; setState(card, card.endState); }
  }
}

// ---------------------------------------------------------------- server events

// The events that aren't about one card, by type.
const EVENTS = {
  hello(e) { reconcile(e); setMuted(e.muted); setVoice(e.elevenlabs); setTalk(e.talk); setAlways(e.always); api.light(!!e.light); },
  sync(e) { reconcile(e); },
  light(e) { api.light(!!e.on); },
  voice(e) { setVoice(e.elevenlabs); },
  talk(e) { setTalk(e.mode); },
  always(e) { setAlways(e.on); },
  mute(e) { setMuted(e.muted); },
  // "Sunday, overlay on" opens the popup here, and off closes it.
  overlay(e) { api.overlay(!!e.on); },
  canvas_close(e) { api.canvasClose(e.id, e.by); },
  task(e) {
    if (e.state === "start") startTask(e);
    else if (e.state === "update") updateTask(e);
    else if (e.state === "end") endTask(e.id);
  },
  canvas(e) { api.canvas(e); },
  chats(e) { setChats(e.chats); },
  mind(e) { setMind(e.mind); },
};

// The events about one card, by type: what Sunday heard, is doing and said.
const CARD_EVENTS = {
  listening(e, id) {
    dropped.delete(id);
    const card = cardFor(id, true);
    card.ear = !!e.ear;
    setState(card, "listening");
    active(card);
    follow(card);
  },
  partial(e, id) {
    if (dropped.has(id)) return;
    const card = cardFor(id, true);
    if (!card.heard) setYou(card, e.text, true);
    follow(card);
  },
  heard(e, id) {
    dropped.delete(id);
    const card = cardFor(id, true);
    setYou(card, e.text, false);
    follow(card);
  },
  status(e, id) {
    const card = cardFor(id, true);
    if (e.kind === "filler") {
      if (!card.reply || card.filler) setReply(card, e.text, true);
    } else {
      if (card.look !== "speaking") setState(card, "thinking");
      setStatus(card, e.kind === "thinking" || e.text === "Thinking" ? "" : e.text);
    }
    active(card);
    follow(card);
  },
  reply(e, id) {
    const card = cardFor(id, true);
    setStatus(card, "");
    setReply(card, (card.filler ? "" : card.reply) + (card.filler ? String(e.text || "").trimStart() : e.text || ""), false);
  },
  speaking(e, id) {
    const card = cardFor(id, true);
    if (e.ear != null) card.ear = !!e.ear;
    card.audible = true;
    setStatus(card, "");
    setState(card, playingState(card));
    active(card);
    follow(card);
    api.canvasSpeaking({ id, speaking: true });
  },
  spoken(e, id) {
    const card = cardFor(id, false);
    api.canvasSpeaking({ id, speaking: false });
    if (card) {
      card.audible = false;
      if (card.finished) { setState(card, card.endState); card.doneAt = Date.now(); }
    }
  },
  announce(e, id) {
    const card = cardFor(id, true, e.source === "late" ? "late" : "announce");
    card.kind = e.source === "late" ? "late" : "announce";
    setYou(card, e.source === "late" ? e.about || "" : "", false, e.source === "late");
    setReply(card, e.text);
    card.audible = true;
    setState(card, playingState(card));
    active(card);
    follow(card);
  },
  done(e, id) {
    const card = cardFor(id, false);
    api.canvasSpeaking({ id, speaking: false });
    if (!card) return;
    if (e.command === "close") finish(card, "closed");
    else if (e.command === "stop" || e.command === "mute") finish(card, "stopped");
    else if (e.interrupted) finish(card, e.cause === "superseded" || e.cause === "redirect" ? "skipped" : "stopped");
    else if (e.error) {
      finish(card, "error");
      card.note = "Sunday ran into a problem with that one. Ask again.";
    } else finish(card);
  },
  idle(e) {
    if (e.id != null) { const c = cardFor(e.id, false); if (!dropUnheard(c)) finish(c); }
    else for (const c of [...cards.values()]) if (!c.finished && !dropUnheard(c)) finish(c);
  },
};

function handle(e) {
  if (Object.hasOwn(EVENTS, e.type)) { EVENTS[e.type](e); return; }
  const id = e.id ?? (e.type === "listening" || e.type === "announce" ? "local-" + ++seq : lastId);
  if (id != null) lastId = id;
  if (Object.hasOwn(CARD_EVENTS, e.type)) CARD_EVENTS[e.type](e, id);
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
    ws.onmessage = (m) => {
      heardAt = Date.now();
      let e;
      try { e = JSON.parse(m.data); } catch (err) { console.warn("an event that isn't JSON was dropped", err); return; }
      try { handle(e); } catch (err) { console.error("handling an event failed", e?.type, err); }
    };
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
  const b = button("tab");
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
  const r = await pi("stop");
  if (!r.ok) console.warn("stop failed", r.error);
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

function renderNow(view, state) {
  setPill($("aPill"), view);
  setText($("aAsked"), view.asked || "");
  const said = $("aSaid");
  setText(said, view.said || "");
  said.classList.toggle("quiet", !!view.quiet);
  said.classList.toggle("tail", !!view.partial);
  setText($("aMeta"), state.card && !view.quiet ? (state.card.ear ? "Heard here · " : "") + timeOf(state.card.at) : "");
  const steps = $("aSteps");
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
  renderNow(view, state);
  // Home shows the voice only while there's something to see: an exchange, the mic off, offline.
  $("aNow").hidden = state.kind === "idle";
  $("aNow").classList.toggle("quiet", !!view.quiet);

  const running = runningTasks();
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
  renderConvos();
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
  const running = runningTasks().length;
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

// Every Claude session running on the Pi, the Mac and the PC, as one list from the Pi (ChatService.py),
// called conversations on screen. Which machine one is on is never shown.
let chats = [];
const CHAT_WORDS = { waiting: "Needs you", working: "In progress", error: "Stopped", idle: "At rest" };

function setChats(list) {
  chats = (list || []).filter((c) => c && c.id);
  dirty();
}

// ---------------------------------------------------------------- the lists

// Conversations and Routines are each a searchable list, rows under headings with a count, and
// the one picked opened over the list with its state pill, facts and sections.

function listRow({ id, picked, dot, title, time, timeCls = "", sub, onOpen }) {
  const row = button(`c-row${picked ? " sel" : ""}`);
  row.dataset.id = id;
  row.setAttribute("role", "option");
  row.setAttribute("aria-selected", String(picked));
  const d = el("span", `cdot ${dot}`);
  d.setAttribute("aria-hidden", "true");
  row.append(d, el("span", "c-title", title), el("span", `c-time${timeCls}`, time));
  if (sub) row.append(sub);
  row.title = title;
  row.addEventListener("click", onOpen);
  return row;
}

// The rows under a heading for each run of items that fall in the same group, with its count.
function groupedRows(items, groupOf, rowOf) {
  const out = [];
  let group = "", head = null, count = 0;
  for (const it of items) {
    const g = groupOf(it);
    if (g !== group) {
      if (head) head.querySelector(".n").textContent = String(count);
      group = g; count = 0;
      head = el("div", "cl-group");
      head.append(el("span", null, g), el("span", "n"));
      out.push(head);
    }
    count++;
    out.push(rowOf(it));
  }
  if (head) head.querySelector(".n").textContent = String(count);
  return out;
}

// A list's foot while the claude.ai sign-in is missing: what it brings, and the button for it.
function signInFoot(foot, title, text, waiting, then) {
  const words = el("div", "grow");
  words.append(el("b", null, title), document.createTextNode(text));
  const b = button("pillbtn ink", "Sign in");
  b.disabled = waiting;
  b.addEventListener("click", async () => {
    b.disabled = true;
    setText(b, "Waiting…");
    try { await api.webChatsSignIn(); } catch (e) {
      console.error("the claude.ai sign-in failed", e);
      b.disabled = false;
      setText(b, "Sign in");
    }
    then();
  });
  foot.replaceChildren(words, b);
}

// Otherwise: how many the list holds, what went wrong if anything, and Refresh.
function countFoot(foot, count, note, onRefresh) {
  const words = el("div", "grow");
  words.append(document.createTextNode(count));
  if (note) words.append(el("b", null, note));
  const r = button("icon-btn");
  r.title = "Refresh";
  r.setAttribute("aria-label", "Refresh");
  r.innerHTML = icon("refresh");
  r.addEventListener("click", onRefresh);
  foot.replaceChildren(words, r);
}

function emptyDetail(box, glyph, title, text) {
  const empty = el("div", "empty");
  const m = iconEl("div", "empty-mark", glyph);
  empty.append(m, el("div", "empty-title", title), el("div", "empty-text", text));
  box.replaceChildren(empty);
}

function statePill(dot, word) {
  const pill = el("span", `state-pill ${dot}`);
  pill.append(el("span", `cdot ${dot}`), document.createTextNode(word));
  return pill;
}

function section(label, ...body) {
  const sec = el("div", "cd-sec");
  sec.append(el("div", "cd-label", label), ...body);
  return sec;
}

function stands(glyph, text) {
  const box = el("div", "cd-stands");
  const g = iconEl("span", "glyph-sm", glyph);
  box.append(g, el("div", "t", text));
  return box;
}

function fact(k, v) {
  const f = el("div", "fact");
  f.append(el("div", "k", k), el("div", "v", v));
  return f;
}

// "/" to search, Escape to clear the search, the arrows through the list, Enter to open.
function listKeys(name, search, list, { query, clear, isOpen, picked, pick, enter }) {
  document.addEventListener("keydown", (e) => {
    if (tab !== name || page) return;
    const inSearch = document.activeElement === search;
    if (e.key === "/" && !inSearch && !(e.target instanceof HTMLInputElement)) { e.preventDefault(); search.focus(); return; }
    if (e.key === "Escape" && inSearch) { if (query()) { search.value = ""; clear(); } else search.blur(); e.stopPropagation(); return; }
    if (e.key === "Enter") { if (enter()) e.preventDefault(); return; }
    if (isOpen() || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
    const rows = [...list.querySelectorAll(".c-row")];
    if (!rows.length) return;
    e.preventDefault();
    const at = rows.findIndex((r) => r.dataset.id === picked());
    const next = rows[Math.max(0, Math.min(rows.length - 1, at + (e.key === "ArrowDown" ? 1 : -1)))];
    if (next) pick(next.dataset.id);
  }, true);
}

// ---------------------------------------------------------------- the details of an answer

// The detail of an answer (tables, steps, code, charts) opens over the popup as Details, the popup
// widening for it, drawn by DetailsView.html in a view MenuBarService.js lays over the slot here.
let detailsShown = null;            // { id, title } while details are up

api.onCanvasOpen(({ id, open, title }) => {
  if (open) detailsShown = { id, title: title || "Details" };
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
