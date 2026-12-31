"use strict";
// The popup: the Reactor, and nothing else. The page keeps its /events connection and its actor while
// the window is hidden, so the mark in the menu bar or the tray is always the same Reactor.

const api = window.sunday;
const LOST_AFTER_MS = 20000;        // out of touch this long, nothing the Core said still holds
const SILENT_AFTER_MS = 35000;      // a connection that says nothing this long is dead
const UNREACHABLE_AFTER_MS = 4000;  // and this long before the Reactor says so
const FIRST_REACH_MS = 20000;       // the first connection of a start gets longer
const MARK_MS = 66;                 // between two frames of the mark while it moves,
const REST_MS = 125;                // while it only breathes,
const STILL_MS = 500;               // and between two looks while it stays as it is
const STEADY_S = 2.5;               // a circumstance that doesn't move is drawn this long, then left as it is

const canvas = document.getElementById("reactor");
const isMac = /Mac/i.test(navigator.platform);
const state = new Circumstance();
const actor = new Reactor.Actor("offline");
state.reachable = false;
document.body.classList.toggle("mac", isMac);

const darkScreen = matchMedia("(prefers-color-scheme: dark)");
const lessMotion = matchMedia("(prefers-reduced-motion: reduce)");

// What the menu on the mark shows as it is now, and what it can switch.
const switches = { muted: false, elevenlabs: null, talk: null, always: null };
let connected = false, machine = "mac", socket = null, shown = false;
let audioPlaying = false;

function send(msg) {
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(msg));
}

let told = "";
function tellMenu() {
  const now = { ...switches, connected, waiting: state.waiting.slice(0, 3).map((c) => ({ title: String(c.title || ""), link: String(c.link || "") })) };
  const key = JSON.stringify(now);
  if (key !== told) { told = key; api.menuState(now); }
}

function handle(e) {
  if (e.type === "hello") {
    Object.assign(switches, { muted: !!e.muted, elevenlabs: !!e.elevenlabs, talk: e.talk || null, always: e.always ?? null });
    api.light(!!e.light);
  } else if (e.type === "mute") switches.muted = !!e.muted;
  else if (e.type === "voice") switches.elevenlabs = !!e.elevenlabs;
  else if (e.type === "talk") switches.talk = e.mode || null;
  else if (e.type === "always") switches.always = e.on == null ? null : !!e.on;
  else if (e.type === "light") api.light(!!e.on);
  // "Sunday, overlay on" opens the popup here, and off closes it.
  else if (e.type === "overlay") api.overlay(!!e.on);
  state.handle(e);
  tellMenu();
  if (e.type !== "level") tick();
}

// The Core counts this computer's sound, and whether the popup is open, from these.
function reportAudio() { send({ type: "audio", machine, playing: audioPlaying }); }
function reportOverlay() { send({ type: "overlay", machine, shown, off: !shown }); }
api.onComputerAudio((playing) => { audioPlaying = playing; reportAudio(); });
api.onDo((msg) => send(msg));

async function connect() {
  const servers = await api.servers();
  machine = await api.machine();
  let i = 0, delay = 1000, heardAt = Date.now(), lostTimer = null;
  let unreachable = setTimeout(() => { state.reachable = false; }, FIRST_REACH_MS);
  const attempt = () => {
    const ws = new WebSocket(servers[i % servers.length]);
    let opened = false;
    ws.onopen = () => {
      opened = true; delay = 1000; socket = ws; heardAt = Date.now();
      clearTimeout(lostTimer); lostTimer = null;
      clearTimeout(unreachable); unreachable = null;
      connected = state.reachable = true;
      api.connection(true);
      reportAudio();
      reportOverlay();
      tellMenu();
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
      if (!lostTimer) lostTimer = setTimeout(() => state.letGo(), LOST_AFTER_MS);
      if (!unreachable && state.reachable) unreachable = setTimeout(() => { state.reachable = false; unreachable = null; }, UNREACHABLE_AFTER_MS);
      if (!opened) i++;
      tellMenu();
      setTimeout(attempt, delay);
      delay = Math.min(delay * 2, 15000);
    };
  };
  attempt();
  setInterval(() => {
    if (socket && socket.readyState === WebSocket.OPEN && Date.now() - heardAt > SILENT_AFTER_MS) socket.close();
  }, 5000);
}

// Moves the one actor to what is happening now.
let last = performance.now(), since = 0, began = null;
function step(now) {
  const real = Math.min(0.25, (now - last) / 1000), dt = real * (lessMotion.matches ? 0.35 : 1);
  last = now;
  const id = state.resolve();
  // When the circumstance last began: the same one beginning again starts its clock over.
  const at = id === "your-turn" ? state.turn && state.turn.from : state.at[id];
  const fresh = id !== actor.id || (at != null && at !== began);
  began = at;
  if (fresh) since = 0;
  else since += dt;
  if (id === "your-turn" && fresh) actor.turn = state.left;
  actor.set(id, false, fresh);
  const w = state.work;
  actor.work(w.ops, w.done);
  const v = state.level(id);
  if (v != null) actor.hear(v);
  actor.step(dt, real);
}

const g = canvas.getContext("2d");
function draw() {
  const w = canvas.clientWidth, h = canvas.clientHeight, d = Math.min(3, devicePixelRatio || 1);
  if (canvas.width !== Math.round(w * d) || canvas.height !== Math.round(h * d)) { canvas.width = Math.round(w * d); canvas.height = Math.round(h * d); }
  g.setTransform(d, 0, 0, d, 0, 0);
  g.clearRect(0, 0, w, h);
  g.translate(w / 2, h / 2);
  Reactor.draw(g, Math.min(w, h) * 0.44, darkScreen.matches ? "black" : "white", actor);
}

// The mark: drawn here, sent as raw pixels. `bar` is what the menu bar or the taskbar looks like.
let bar = "black", resting = true;
const px = isMac ? 36 : 32;
const small = new OffscreenCanvas(px, px);
const mg = small.getContext("2d", { willReadFrequently: true });
const MOVES = new Set(["name", "you", "thinking", "working", "talking", "interrupt", "your-turn", "news", "needs-you", "finished", "trouble"]);
let markAt = 0;
const moving = () => MOVES.has(actor.id) || since < STEADY_S;
const still = () => !moving() && (resting || actor.id !== "ready" || lessMotion.matches);

function drawMark(now) {
  if (still() || now - markAt < MARK_MS - 4) return;
  markAt = now;
  mg.setTransform(1, 0, 0, 1, 0, 0);
  mg.clearRect(0, 0, px, px);
  mg.translate(px / 2, px / 2);
  Reactor.mark(mg, px * 0.46, actor, bar);
  const data = mg.getImageData(0, 0, px, px).data;
  // Electron takes the platform's own order: blue, green, red, alpha, already multiplied by alpha.
  for (let i = 0; i < data.length; i += 4) {
    const a = data[i + 3] / 255, r = data[i];
    data[i] = Math.round(data[i + 2] * a);
    data[i + 1] = Math.round(data[i + 1] * a);
    data[i + 2] = Math.round(r * a);
  }
  api.mark(new Uint8Array(data.buffer), px);
}

// Full frames while the popup is open; only the mark while it isn't.
let timer = null;
function frame(now) {
  step(now);
  drawMark(now);
  if (shown) { draw(); requestAnimationFrame(frame); }
}
function tick() {
  clearTimeout(timer);
  if (shown) return;
  frame(performance.now());
  timer = setTimeout(tick, moving() ? MARK_MS : still() ? STILL_MS : REST_MS);
}
tick();

api.onBar((b, calm) => { bar = b; resting = calm; since = 0; tick(); });
api.onShown((on) => {
  const was = shown;
  shown = !!on;
  reportOverlay();
  if (shown && !was) { canvas.focus(); requestAnimationFrame(frame); }
  tick();
});

// A press stops what Sunday is doing, turns the microphone back on, or starts a listen here.
async function press() {
  const now = state.resolve(), asked = state.now && !state.now.over ? state.now : null;
  if (now === "mic-off") send({ type: "unmute" });
  else if (state.talking || asked && asked.doing !== "you") api.stop();
  else if (!asked) await api.listen();
}
canvas.addEventListener("click", press);
canvas.addEventListener("contextmenu", (e) => { e.preventDefault(); api.menu(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { e.preventDefault(); api.hide(); }
  else if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); press(); }
});

connect().catch((e) => console.error("connecting failed", e));
