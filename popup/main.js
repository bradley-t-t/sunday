// Sunday's desktop app. On the Mac it lives in the menu bar: its mark there drops a glass menu with
// everything Sunday, which grows into a full app window when he wants more (menubar.js, app.html).
// On Windows it is the overlay: a clear deck over the screen holds the panels (what is being said,
// the work in progress, the status, the controls and the earlier answers), each a card on the
// system's own material in a window of its own, and focus mode folds all of it down to a small bar.
// The deck page owns the connection to Sunday there and opens the panels; this process places them
// and owns what the page cannot: the details sheet, the hotkeys, the tray and the game watch.
// On both it keeps the link to the brain, the audio meter, the screen frame, and on the Mac the ear.

const { spawn } = require("child_process");
const { app, BrowserWindow, screen, ipcMain, Tray, Menu, nativeImage, nativeTheme, globalShortcut, clipboard, systemPreferences } = require("electron");
const fs = require("fs");
const net = require("net");
const os = require("os");
const path = require("path");

const TUNNEL_PORT = 18794;
const CAR_TUNNEL_PORT = 18795;
// SUNDAY_EVENTS points a development copy at another events server. It keeps its own settings
// and leaves the tunnel, the ear, the meter, the game watch and the login item to the installed app.
const DEV = process.env.SUNDAY_EVENTS || "";
// Where the voice server is: `host` in the owner's profile (tools/mtoa_config.py), read
// from this machine's profile or, for a copy built elsewhere, the host.json `npm run host`
// bakes in beside this file.
function hostSettings() {
  const home = os.homedir();
  const files = process.env.MTOA_CONFIG ? [process.env.MTOA_CONFIG]
    : [path.join(home, ".claude", "profile", "mtoa.json"), path.join(home, ".config", "mtoa", "mtoa.json"),
       path.join(__dirname, "host.json")];
  for (const file of files) {
    try {
      const host = JSON.parse(fs.readFileSync(file, "utf8")).host;
      if (host && (host.ssh || host.lan_ip || host.tailnet_ip)) return host;
    } catch (_) { /* not there or not readable: try the next */ }
  }
  return {};
}
const HOST = hostSettings();
const VOICE_PORT = HOST.voice_port || 8794;
const CAR_PORT = HOST.car_port || 8795;
const SERVERS = DEV ? [DEV] : process.platform === "darwin"
  // On the Mac a new app needs Local Network permission to reach the LAN, and
  // this Mac's Tailscale is a localhost proxy. An SSH tunnel through the same
  // route `ssh <host.ssh>` uses avoids both, at home or away.
  ? [`ws://127.0.0.1:${TUNNEL_PORT}/events`]
  : [HOST.lan_ip, HOST.tailnet_ip].filter(Boolean).map((ip) => `ws://${ip}:${VOICE_PORT}/events`);

const isMac = process.platform === "darwin";
const isWindows = process.platform === "win32";
let deck = null;
let tray = null;
let menubar = null;       // the Mac's menu bar app (menubar.js)
let connected = false;
let audioPlaying = false;
let elevenlabs = null;   // unknown until the server says

if (DEV) app.setPath("userData", path.join(app.getPath("temp"), "sunday-dev"));
if (!app.requestSingleInstanceLock()) app.quit();
// Light or dark, as the system is: every page follows prefers-color-scheme.
nativeTheme.themeSource = "system";

// ---------------------------------------------------------------- settings

const settingsFile = () => path.join(app.getPath("userData"), "settings.json");
// mode: "deck" or "focus". pass: the panels let clicks through to what is under them.
// layouts: the panels he has moved or resized, per screen size. gameHide: the overlay steps
// aside while a game runs, on unless he turns it off. gameHideSet: set once the on-by-default was applied to saved settings.
// On the Mac: live, the caption under the menu bar while he talks to Sunday; frame, the line round
// the screen while the speaker listens.
let settings = { ear: true, mode: "deck", pass: false, layouts: {}, gameHide: true, live: true, frame: true };

function loadSettings() {
  try { settings = { ...settings, ...JSON.parse(fs.readFileSync(settingsFile(), "utf8")) }; } catch (_) {}
  // Settings saved before games hid the overlay by default carry an off he never chose.
  if (!settings.gameHideSet) { settings.gameHide = true; settings.gameHideSet = true; saveSettings(); }
}

function saveSettings() {
  try { fs.writeFileSync(settingsFile(), JSON.stringify(settings, null, 2)); } catch (_) {}
}

// What the page that owns the connection is told: the deck on Windows, the menu bar window on the Mac.
function sendPage(channel, ...data) {
  if (menubar) menubar.send(channel, ...data);
  else if (deck && !deck.isDestroyed()) deck.webContents.send(channel, ...data);
}
const sendDeck = sendPage;

// ---------------------------------------------------------------- Sunday's mark

// The sun, drawn here as pixels so nothing depends on an image file or an SVG decoder: a disc and
// eight short rounded rays on a 32-unit grid. Hollow while the brain can't be reached, struck
// through while the microphone is off. While Sunday listens or speaks its rays rise and fall like a
// voice, and while it thinks a longer ray goes round. On the Mac it is a template image the menu
// bar tints; on Windows it is white or black to suit the taskbar.
const SUN_FRAMES = 24;
const MOVING = new Set(["listening", "thinking", "speaking"]);
const sunCache = new Map();

function sunShapes(kind, f) {
  const t = (f / SUN_FRAMES) * Math.PI * 2;
  const shapes = [];
  if (kind === "offline") shapes.push({ ring: [16, 16, 5.6, 0.95] });
  else shapes.push({ disc: [16, 16, 6.3] });
  for (let i = 0; i < 8; i++) {
    let len = 3.2;
    if (kind === "listening") len = 1.8 + 2.4 * (0.5 + 0.5 * Math.sin(t * 2 + i * 0.8));
    else if (kind === "speaking") len = 1.5 + 2.9 * (0.5 + 0.5 * Math.sin(t * 3 + i * 1.7));
    else if (kind === "thinking") {
      const d = (((i - (f / SUN_FRAMES) * 8) % 8) + 8) % 8;
      len = 1.3 + 3.1 * Math.pow(1 - d / 8, 2);
    }
    const a = (i * 45 - 90) * Math.PI / 180, r0 = 9.8, r1 = r0 + len;
    shapes.push({ seg: [16 + r0 * Math.cos(a), 16 + r0 * Math.sin(a), 16 + r1 * Math.cos(a), 16 + r1 * Math.sin(a), 1.4] });
  }
  return shapes;
}

function segDist(px, py, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay;
  const k = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(px - ax - k * dx, py - ay - k * dy);
}

function sunImage(kind, frame = 0) {
  const f = MOVING.has(kind) ? ((frame % SUN_FRAMES) + SUN_FRAMES) % SUN_FRAMES : 0;
  const dark = !isMac && (nativeTheme.shouldUseDarkColorsForSystemIntegratedUI ?? nativeTheme.shouldUseDarkColors);
  const key = `${kind}:${f}:${dark ? 1 : 0}`;
  if (sunCache.has(key)) return sunCache.get(key);
  const px = isMac ? 36 : 32, s = px / 32, ink = dark ? 255 : 0;
  const shapes = sunShapes(kind, f);
  const slash = kind === "muted" ? [6.5, 6.5, 25.5, 25.5] : null;
  const buf = Buffer.alloc(px * px * 4);
  for (let y = 0; y < px; y++) {
    for (let x = 0; x < px; x++) {
      const ux = (x + 0.5) / s, uy = (y + 0.5) / s;
      let d = Infinity;
      for (const sh of shapes) {
        if (sh.disc) d = Math.min(d, Math.hypot(ux - sh.disc[0], uy - sh.disc[1]) - sh.disc[2]);
        else if (sh.ring) d = Math.min(d, Math.abs(Math.hypot(ux - sh.ring[0], uy - sh.ring[1]) - sh.ring[2]) - sh.ring[3]);
        else d = Math.min(d, segDist(ux, uy, ...sh.seg.slice(0, 4)) - sh.seg[4]);
      }
      let a = Math.max(0, Math.min(1, 0.5 - d * s));
      if (slash) {
        const sd = segDist(ux, uy, ...slash);
        a *= 1 - Math.max(0, Math.min(1, 0.5 - (sd - 2.9) * s));
        a = Math.max(a, Math.max(0, Math.min(1, 0.5 - (sd - 1.35) * s)));
      }
      const o = (y * px + x) * 4, v = Math.round(ink * a);
      buf[o] = v; buf[o + 1] = v; buf[o + 2] = v; buf[o + 3] = Math.round(255 * a);
    }
  }
  const img = nativeImage.createFromBitmap(buf, { width: px, height: px, scaleFactor: 2 });
  if (isMac) img.setTemplateImage(true);
  sunCache.set(key, img);
  return img;
}

// ---------------------------------------------------------------- the deck and its panels (Windows)

// The deck covers the work area of one screen, the one the cursor was on when it opened or was
// last called to. It draws next to nothing itself, and every click goes through it. The panels are
// opened by the page, blank, and allowed here only by these names; each has acrylic behind it and
// is placed where the page asks relative to the deck.
const PANELS = new Set(["caption", "task0", "task1", "task2", "task3", "status", "dock", "head", "toasts", "recent"]);
// Pass Clicks lets the pointer through every panel but these, so it can always be turned off.
const ALWAYS_CLICKABLE = new Set(["status", "dock", "head"]);
const panels = new Map();       // name -> its window
const marks = new Map();        // name -> the page load that opened it
const wantedAt = new Map();     // name -> where the page wants it, relative to the deck; null hides it

const cursorDisplay = () => screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
const isRect = (r) => r && ["x", "y", "width", "height"].every((k) => Number.isFinite(r[k])) && r.width > 0 && r.height > 0;

// Every space, and over full-screen apps.
function allSpaces(w) {
  w.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
}

function panelWindow() {
  return {
    width: 400,
    height: 200,
    show: false,
    frame: false,
    resizable: false,
    movable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    focusable: false,
    acceptFirstMouse: true,
    hasShadow: true,
    roundedCorners: true,
    backgroundMaterial: "acrylic",
    backgroundColor: "#00000000",
  };
}

function createDeck() {
  deck = new BrowserWindow({
    ...deckArea(cursorDisplay()),
    show: false,
    frame: false,
    transparent: true,
    backgroundColor: "#00000000",
    hasShadow: false,
    resizable: false,
    movable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    focusable: false,
    enableLargerThanScreen: true,
    webPreferences: { preload: path.join(__dirname, "preload.js"), backgroundThrottling: false, spellcheck: false },
  });
  // The panels are raised over it.
  deck.setAlwaysOnTop(true, "screen-saver");
  allSpaces(deck);
  deck.setIgnoreMouseEvents(true);
  deck.webContents.on("will-navigate", (e) => e.preventDefault());
  // A panel's window name is its name, an @ and a mark for the page load that opened it. A load
  // opens each panel once; a later load's panel takes the place of the one before it.
  const nameOf = (frameName) => String(frameName).split("@");
  deck.webContents.setWindowOpenHandler(({ url, frameName }) => {
    const [name, mark] = nameOf(frameName);
    if (url !== "about:blank" || !PANELS.has(name) || (panels.has(name) && marks.get(name) === mark)) return { action: "deny" };
    return { action: "allow", overrideBrowserWindowOptions: panelWindow() };
  });
  deck.webContents.on("did-create-window", (w, details) => {
    const [name, mark] = nameOf(details.frameName);
    const old = panels.get(name);
    if (old && old !== w && !old.isDestroyed()) old.destroy();
    panels.set(name, w);
    marks.set(name, mark);
    w.setAlwaysOnTop(true, "screen-saver");
    allSpaces(w);
    if (settings.pass && !ALWAYS_CLICKABLE.has(name)) w.setIgnoreMouseEvents(true);
    w.webContents.on("will-navigate", (e) => e.preventDefault());
    w.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    w.on("closed", () => {
      if (panels.get(name) === w) { panels.delete(name); wantedAt.delete(name); }
    });
  });
  deck.webContents.on("render-process-gone", () => {
    closePanels();
    setTimeout(() => { if (deck && !deck.isDestroyed()) deck.reload(); }, 1000);
  });
  deck.webContents.on("did-finish-load", () => {
    sendAudio();
    sendDeck("overlay-state", overlayState());
  });
  deck.loadFile("deck.html");
  deck.once("ready-to-show", () => { if (overlayShown()) { deck.showInactive(); raisePanels(); clearDesktop("start"); } });
}

function closePanels() {
  for (const w of panels.values()) if (!w.isDestroyed()) w.destroy();
  panels.clear();
  marks.clear();
  wantedAt.clear();
}

function placePanel(name) {
  const w = panels.get(name), r = wantedAt.get(name);
  if (!w || w.isDestroyed()) return;
  // While the overlay fades away its panels stay where they are until it has gone.
  if (closing && name !== "head") return;
  // With the overlay off, only the head shows: the small bar, while he is speaking to Sunday.
  if (!r || (!overlayShown() && (name !== "head" || gameRule()))) {
    if (w.isVisible()) w.hide();
    return;
  }
  const b = deck.getBounds();
  w.setBounds({ x: Math.round(b.x + r.x), y: Math.round(b.y + r.y), width: Math.round(r.width), height: Math.round(r.height) });
  if (!w.isVisible()) {
    w.setOpacity(overlayShown() || closing ? overlayAlpha : 1);
    w.showInactive();
    raise(w);
  }
}

function placePanels() {
  for (const name of panels.keys()) placePanel(name);
}

function raisePanels() {
  for (const w of panels.values()) if (!w.isDestroyed() && w.isVisible()) raise(w);
}

function deckArea(display) {
  return display.workArea;
}

function moveDeck(display) {
  deck.setBounds(deckArea(display));
  placePanels();
  fitCanvas();
}

function refitDeck() {
  // A display came, went or changed: the deck takes its screen again.
  if (!deck || deck.isDestroyed()) return;
  moveDeck(screen.getDisplayMatching(deck.getBounds()));
}

function setPass(on) {
  settings.pass = on;
  saveSettings();
  for (const [name, w] of panels) if (!w.isDestroyed() && !ALWAYS_CLICKABLE.has(name)) w.setIgnoreMouseEvents(on);
}

// Windows lets the taskbar, once used, cover even a topmost window, so the panels and the
// frame take the top again whenever they appear.
function raise(w) {
  if (isWindows && !w.isDestroyed()) w.setAlwaysOnTop(true, "screen-saver");
}

// ---------------------------------------------------------------- the hotkeys and the overlay switch (Windows)

// OVERLAY_KEY shows or hides the whole overlay: Alt+Space, two keys under one hand. DECK_KEY
// switches between the deck and focus, and from another screen brings the deck to the screen the
// cursor is on.
//
// With Hide During Games on (it is on unless he turns it off, from the tray or Settings), the
// overlay stays off while a game is running, unless he turns it on: by voice ("Sunday, overlay
// on"), with OVERLAY_KEY, or from the tray. Turned on during a game, it stays on until he turns it
// off or that game ends; then the default, on, comes back. Turned off with no game running, it
// stays off, across restarts, until he turns it on. Sunday still hears and answers him the whole
// time; only what is drawn on this screen waits. game-watch.ps1 says which game.
const OVERLAY_KEY = "Alt+Space";
const DECK_KEY = "Control+Alt+Shift+D";
let gaming = null;          // { game, pid, why } while a game is running
let gameOn = false;         // turned on during the game now running
let overlayWas = true;
let overlayLog = null;

function logOverlay(line) {
  if (!isWindows) return;
  try {
    if (!overlayLog) {
      const dir = app.getPath("logs");
      fs.mkdirSync(dir, { recursive: true });
      const file = path.join(dir, "overlay.log");
      try { if (fs.statSync(file).size > 1 << 20) fs.renameSync(file, file + ".1"); } catch (_) {}
      overlayLog = fs.createWriteStream(file, { flags: "a" });
    }
    overlayLog.write(`${new Date().toISOString()} ${line}\n`);
  } catch (_) {}
}

// A game counts only while he has asked the overlay to step aside for games.
const gameRule = () => !!(gaming && settings.gameHide);

function overlayShown() {
  return gameRule() ? gameOn : !settings.overlayOff;
}

function setGameHide(on) {
  settings.gameHide = on;
  gameOn = false;
  saveSettings();
  logOverlay(`hide during games ${on ? "on" : "off"}`);
  applyOverlay();
}

function overlayState() {
  return { shown: overlayShown(), game: gaming?.game || null, off: !!settings.overlayOff, gameOn };
}

function setOverlay(on, by) {
  const rule = gameRule();
  if (rule) gameOn = on;
  if (on) settings.overlayOff = false;
  else if (!rule) settings.overlayOff = true;
  saveSettings();
  logOverlay(`overlay ${on ? "on" : "off"} by ${by}${rule ? ` during ${gaming.game}` : ""}`);
  applyOverlay(!on);
  // Turned on, the overlay is always the whole deck; the small bar is for when it is off.
  if (on) sendDeck("toggle-mode", "deck");
  if (on && (by === "hotkey" || by === "tray")) sendDeck("notice", rule ? "Overlay on until the game ends" : "Overlay on");
}

function setGaming(g) {
  const was = gaming;
  if (was?.pid === g?.pid) { gaming = g; return; }
  gaming = g;
  gameOn = false;           // a new game starts hidden; an ended one takes its "on" with it
  logOverlay(g ? `game: ${g.game} (pid ${g.pid}, ${g.why})` : `game ended: ${was.game}`);
  applyOverlay();
}

// Whenever the overlay opens (at start, when it is turned back on, or when focus mode gives way
// to the deck) every other window is minimized, as Win+M does, so the deck has the screen.
let clearedAt = 0;
let returnTo = null;      // { minimized: true } once it has minimized his windows
function clearDesktop(why) {
  if (!isWindows || Date.now() - clearedAt < 1500) return;
  clearedAt = Date.now();
  // Noted once for as long as the deck is up, before anything is hidden.
  if (!returnTo) returnTo = { minimized: true };
  startSettle(WIN_CLEAR_MAX_MS);
  const p = spawn("powershell.exe", ["-NoProfile", "-WindowStyle", "Hidden", "-Command",
    "(New-Object -ComObject Shell.Application).MinimizeAll()"], { stdio: "ignore", windowsHide: true });
  p.on("exit", (code) => {
    logOverlay(`minimized every other app (${why}, exit ${code})`);
    // The overlay's own windows never minimize, but they take the top again after.
    if (overlayShown() && deck && !deck.isDestroyed()) { deck.showInactive(); raisePanels(); }
    if (settling) startSettle(FRONT_SETTLE_MS);
  });
}

// When he turns to another window while the overlay is open, the overlay turns off so that window
// has the screen; the hotkey brings it back. front-watch.ps1 prints each window that comes to the
// front. Sunday's own windows, the desktop and the taskbar never count. Clearing the desktop moves
// the front itself, so while it settles nothing turns the overlay off at once: whatever is in
// front when it has settled is judged then, so an app he opens in that moment still counts.
const FRONT_SETTLE_MS = 1500;
const WIN_CLEAR_MAX_MS = 10000;   // settles FRONT_SETTLE_MS after the minimize, or by this
const DESKTOP_CLASSES = new Set(["Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"]);
let frontWatch = null;
let lastFront = null;     // { pid, what }: the last window to come to the front
let settling = null;      // the timer that ends the settle after the desktop is cleared

function startSettle(ms) {
  if (!settling) lastFront = null;
  clearTimeout(settling);
  settling = setTimeout(endSettle, ms);
}

function endSettle() {
  clearTimeout(settling);
  settling = null;
  closeFor(lastFront);
}

const ownApp = (pid) => pid === process.pid || app.getAppMetrics().some((m) => m.pid === pid);
const desktopApp = (what) => DESKTOP_CLASSES.has(what);

function startFrontWatch() {
  if (app.isQuitting || !isWindows) return;
  const res = app.isPackaged ? process.resourcesPath : path.join(__dirname, "native");
  frontWatch = spawn("powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
    "-File", path.join(res, "front-watch.ps1")], { stdio: ["ignore", "pipe", "ignore"], windowsHide: true });
  let buf = "";
  frontWatch.stdout.on("data", (d) => {
    buf += d.toString();
    const lines = buf.split(/\r?\n/);
    buf = lines.pop();
    for (const line of lines) frontChanged(line);
  });
  frontWatch.on("exit", () => { frontWatch = null; setTimeout(startFrontWatch, 5000); });
}

function frontChanged(line) {
  const [pidText, what = ""] = line.split("\t");
  const pid = Number(pidText);
  if (!pid) return;
  lastFront = { pid, what };
  if (!settling) closeFor(lastFront);
}

function closeFor(front) {
  if (!front || ownApp(front.pid) || desktopApp(front.what) || !overlayShown()) return;
  // He turned to that window, so it keeps the front and the rest stay out of the way.
  returnTo = null;
  setOverlay(false, `${front.what || front.pid} coming to the front`);
}

// Closing the deck himself (the hotkey, the tray, by voice) puts back the windows it minimized.
// A game hiding the overlay puts nothing back.
function goBack() {
  const to = returnTo;
  returnTo = null;
  if (isWindows && to) {
    spawn("powershell.exe", ["-NoProfile", "-WindowStyle", "Hidden", "-Command",
      "(New-Object -ComObject Shell.Application).UndoMinimizeALL()"], { stdio: "ignore", windowsHide: true });
    logOverlay("put back the windows it minimized");
  }
}

function applyOverlay(back = false) {
  const on = overlayShown();
  if (on !== overlayWas) {
    overlayWas = on;
    if (on) openOverlay();
    else closeOverlay(back);
  }
  sendDeck("overlay-state", overlayState());
  updateTray();
}

// The overlay comes and goes with a short fade rather than at a cut. Opening, the desktop clears
// first, and then the panels fade up as their cards settle into place. Closing, the panels fade
// away, and when he closed it himself his windows come back. The panels fade as windows (their
// material is the window's own); the deck page moves the cards (overlay-anim).
const CLEAR_MS = 320;         // the desktop clearing before the panels come up
const RISE_MS = 240;          // the panels fading up
const SINK_MS = 180;          // the panels fading away
let motion = 0;               // the transition under way; a newer one cancels it
let overlayAlpha = 1;         // the panels' opacity
let closing = false;

const later = (task, ms, fn) => setTimeout(() => { if (task === motion) fn(); }, ms);

function fadePanels(task, to, ms, done) {
  const from = overlayAlpha, start = Date.now();
  const step = () => {
    if (task !== motion) return;
    const k = ms > 0 ? Math.min(1, (Date.now() - start) / ms) : 1;
    overlayAlpha = from + (to - from) * (1 - Math.pow(1 - k, 3));
    for (const [name, w] of panels) {
      if (!w.isDestroyed() && w.isVisible() && (overlayShown() || closing || name !== "head")) w.setOpacity(overlayAlpha);
    }
    if (k < 1) setTimeout(step, 16);
    else done?.();
  };
  step();
}

function openOverlay() {
  const task = ++motion;
  const quick = reducedMotion();
  closing = false;
  if (deck && !deck.isDestroyed() && !deck.webContents.isLoading()) deck.showInactive();
  if (!quick) overlayAlpha = 0;
  placePanels();
  sendDeck("overlay-anim", "sink");
  clearDesktop("overlay on");
  raisePanels();
  if (lit) for (const f of frames) if (!f.isDestroyed() && !f.webContents.isLoading()) showFrame(f);
  later(task, quick ? 0 : CLEAR_MS, () => {
    sendDeck("overlay-anim", "rise");
    fadePanels(task, 1, quick ? 0 : RISE_MS);
    if (canvasHeld && Date.now() - canvasHeld.at < CANVAS_HOLD_MS) openCanvas(canvasHeld.payload);
    canvasHeld = null;
  });
}

function closeOverlay(back) {
  const task = ++motion;
  const quick = reducedMotion();
  // Only a close he made himself goes back to where he was; turning to an app keeps that app.
  if (!back) returnTo = null;
  const restore = back && !!returnTo;
  closing = true;
  for (const f of frames) if (!f.isDestroyed()) f.hide();
  holdCanvas();
  sendDeck("overlay-anim", "sink");
  fadePanels(task, 0, quick ? 0 : SINK_MS, () => {
    closing = false;
    for (const [name, w] of panels) if (name !== "head" && !w.isDestroyed()) w.hide();
    placePanel("head");
    // While he is still talking to Sunday the head stays on as the small bar, so it comes back up.
    const head = panels.get("head");
    if (head && !head.isDestroyed() && head.isVisible()) riseHead(task, head, quick ? 0 : RISE_MS);
    if (deck && !deck.isDestroyed()) deck.hide();
    if (restore) goBack();
  });
}

function riseHead(task, w, ms) {
  const start = Date.now();
  const step = () => {
    if (task !== motion || w.isDestroyed()) return;
    const k = ms > 0 ? Math.min(1, (Date.now() - start) / ms) : 1;
    w.setOpacity(1 - Math.pow(1 - k, 3));
    if (k < 1) setTimeout(step, 16);
  };
  step();
}

const reducedMotion = () => {
  try { return !!systemPreferences.getAnimationSettings().prefersReducedMotion; } catch (_) { return false; }
};

function deckKey() {
  if (!overlayShown()) {
    setOverlay(true, "hotkey");
    sendDeck("toggle-mode", "deck");
    return;
  }
  const d = cursorDisplay();
  if (d.id !== screen.getDisplayMatching(deck.getBounds()).id) {
    moveDeck(d);
    sendDeck("toggle-mode", "deck");
  } else sendDeck("toggle-mode", null);
}

let watcher = null;
function startGameWatch() {
  if (!isWindows || app.isQuitting) return;
  const res = app.isPackaged ? process.resourcesPath : path.join(__dirname, "native");
  watcher = spawn("powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
    "-File", path.join(res, "game-watch.ps1")], { stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
  let buf = "";
  watcher.stdout.on("data", (d) => {
    buf += d.toString();
    const lines = buf.split(/\r?\n/);
    buf = lines.pop();
    for (const line of lines) {
      try {
        const g = JSON.parse(line);
        setGaming(g.gaming ? { game: String(g.game), pid: g.pid, why: String(g.why || "") } : null);
      } catch (_) {}
    }
  });
  watcher.stderr.on("data", (d) => logOverlay("game-watch: " + d.toString().trim()));
  watcher.on("exit", (code) => {
    watcher = null;
    logOverlay(`game-watch exited (${code})`);
    setTimeout(startGameWatch, 5000);
  });
}

function startKeys() {
  const shown = globalShortcut.register(OVERLAY_KEY, () => setOverlay(!overlayShown(), "hotkey"));
  logOverlay(shown ? `hotkey ${OVERLAY_KEY} registered` : `hotkey ${OVERLAY_KEY} is taken by another app`);
  const mode = globalShortcut.register(DECK_KEY, deckKey);
  logOverlay(mode ? `hotkey ${DECK_KEY} registered` : `hotkey ${DECK_KEY} is taken by another app`);
}

// ---------------------------------------------------------------- the details sheet (Windows)

// The detail of an answer: tables, steps, code and charts, laid out as a document on a sheet of the
// same material as the panels. On the deck it sits in the middle column, under the live exchange;
// in focus mode it comes down from the top of the screen. It is as tall as its content, up to the
// room it has, and it goes on Esc, its close button, the Details button, a dismissal said to
// Sunday, or his next question; never on a timer. It follows the overlay switch and the game rule:
// held back while the overlay is off, it comes up if he turns the overlay on within CANVAS_HOLD_MS.
// On the Mac the details open in the app window instead (menubar.js).
const CANVAS_HOLD_MS = 120000;
const ESC = "Escape";
let canvasWin = null;
let canvasReady = false;
let canvasShown = null;       // the details on screen
let canvasLast = null;        // the last shown, which Show Details can bring back
let canvasHeld = null;        // { payload, at }: held back by the overlay switch or a game
let canvasPending = null;     // waiting on the page to load
let canvasHideTimer = null;
let canvasNext = null;        // arrived while the last one was still fading out
let detailsAt = null;         // where the deck page wants the details, relative to the deck
let detailsHeight = 0;        // how tall the details' own content is

function createCanvas() {
  canvasReady = false;
  canvasWin = new BrowserWindow({
    show: false,
    frame: false,
    resizable: false,
    movable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    focusable: false,           // never takes the keyboard or the foreground from what he is doing
    acceptFirstMouse: true,
    hasShadow: true,
    roundedCorners: true,
    backgroundMaterial: "acrylic",
    backgroundColor: "#00000000",
    webPreferences: { preload: path.join(__dirname, "canvas-preload.js"), spellcheck: false },
  });
  canvasWin.setAlwaysOnTop(true, "screen-saver");
  allSpaces(canvasWin);
  canvasWin.webContents.on("will-navigate", (e) => e.preventDefault());
  canvasWin.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  canvasWin.loadFile("canvas.html");
  canvasWin.on("closed", () => { canvasWin = null; canvasReady = false; });
}

function detailsBounds() {
  const b = deck.getBounds();
  const r = detailsAt || { x: Math.round((b.width - Math.min(860, b.width - 128)) / 2), y: 52, width: Math.min(860, b.width - 128), height: b.height - 104 };
  const height = detailsHeight ? Math.min(r.height, Math.max(140, detailsHeight)) : r.height;
  return { x: Math.round(b.x + r.x), y: Math.round(b.y + r.y), width: Math.round(r.width), height: Math.round(height) };
}

function fitCanvas() {
  if (canvasShown && canvasWin && !canvasWin.isDestroyed()) canvasWin.setBounds(detailsBounds());
}

function report(id, shown, why = "") {
  sendDeck("canvas-report", { id, shown, why });
}

function canvasArrived(payload) {
  if (canvasShown?.closing) { canvasNext = payload; return; }
  if (!overlayShown()) {
    const first = canvasHeld?.payload.id !== payload.id;
    canvasHeld = { payload, at: canvasHeld?.at && !first ? canvasHeld.at : Date.now() };
    if (first) {
      logOverlay(`canvas held back${gameRule() ? ` for ${gaming.game}` : ", overlay off"}: ${payload.title || "untitled"}`);
      report(payload.id, false, gameRule() ? `${gaming.game} is running` : "the overlay is off");
    }
    return;
  }
  if (canvasShown) {
    // The same details grown, or new ones over them: the page swaps the contents in place.
    const fresh = canvasShown.id !== payload.id;
    canvasShown = canvasLast = payload;
    canvasWin.webContents.send("update", payload);
    if (fresh) { report(payload.id, true); sendDeck("canvas-open", { id: payload.id, open: true }); }
    return;
  }
  openCanvas(payload);
}

function openCanvas(payload) {
  if (!canvasWin || canvasWin.isDestroyed()) createCanvas();
  clearTimeout(canvasHideTimer);
  canvasShown = canvasLast = payload;
  canvasHeld = null;
  detailsHeight = 0;
  // The deck makes room for the details first, then they come up where it made it.
  sendDeck("canvas-open", { id: payload.id, open: true });
  const go = () => {
    if (canvasShown !== payload && canvasShown?.id !== payload.id) return;
    canvasWin.setBounds(detailsBounds());
    canvasWin.webContents.send("show", canvasShown);
    canvasWin.showInactive();
    raisePanels();
    for (const f of frames) if (lit && !f.isDestroyed() && f.isVisible()) raise(f);
    if (!globalShortcut.isRegistered(ESC) && !globalShortcut.register(ESC, () => closeCanvas("esc", true))) {
      logOverlay("Esc is taken by another app; the details close by voice or their button");
    }
  };
  if (canvasReady) setTimeout(go, 60);
  else canvasPending = go;
  report(payload.id, true);
  logOverlay(`canvas shown: ${payload.title || "untitled"}`);
}

function hideCanvasNow() {
  clearTimeout(canvasHideTimer);
  if (globalShortcut.isRegistered(ESC)) globalShortcut.unregister(ESC);
  if (canvasWin && !canvasWin.isDestroyed() && canvasWin.isVisible()) canvasWin.hide();
}

function canvasGone() {
  const id = canvasShown?.id;
  canvasShown = null;
  hideCanvasNow();
  canvasHideTimer = null;
  if (id) sendDeck("canvas-open", { id, open: false });
  if (canvasNext) {
    const payload = canvasNext;
    canvasNext = null;
    canvasArrived(payload);
  }
}

function closeCanvas(by, here, id) {
  // here: he closed it on this screen, so the brain hears and takes it down everywhere else.
  if (!canvasShown || (id && canvasShown.id !== id)) {
    if (canvasHeld && (!id || canvasHeld.payload.id === id)) canvasHeld = null;
    return;
  }
  if (canvasShown.closing) return;
  canvasShown.closing = true;
  if (here) sendDeck("canvas-closed-here", { id: canvasShown.id, by });
  logOverlay(`canvas closed by ${by}`);
  if (globalShortcut.isRegistered(ESC)) globalShortcut.unregister(ESC);
  canvasWin.webContents.send("close", by);
  // The page says when its own fade is done; if it never does, it goes anyway.
  clearTimeout(canvasHideTimer);
  canvasHideTimer = setTimeout(canvasGone, 700);
}

function holdCanvas() {
  // The overlay went off (a game started, or he turned it off) with the details up.
  if (!canvasShown) return;
  canvasHeld = { payload: canvasShown, at: Date.now() };
  logOverlay(`canvas held back${gameRule() ? ` for ${gaming.game}` : ", overlay off"}: ${canvasShown.title || "untitled"}`);
  canvasWin.webContents.send("close", "overlay off");
  canvasGone();
}

// What the deck and the details sheet say. The Mac's menu bar window and its details view have
// channels of their own (menubar.js).
function overlayIpc() {
  ipcMain.on("place", (_e, name, r) => {
    if (!PANELS.has(name)) return;
    wantedAt.set(name, isRect(r) ? r : null);
    placePanel(name);
  });
  ipcMain.on("pass", (_e, on) => setPass(!!on));
  ipcMain.on("ui", (_e, s) => {
    if (!s || (s.mode !== "deck" && s.mode !== "focus")) return;
    if (s.mode === "deck" && settings.mode === "focus" && overlayShown()) clearDesktop("deck");
    settings.mode = s.mode;
    settings.pass = !!s.pass;
    if (s.layouts && typeof s.layouts === "object") settings.layouts = s.layouts;
    saveSettings();
    updateTray();
  });
  ipcMain.handle("ui-state", () => ({ mode: settings.mode, pass: !!settings.pass, layouts: settings.layouts || {} }));
  ipcMain.on("settings-menu", () => {
    const owner = panels.get(settings.mode === "focus" ? "head" : "dock");
    Menu.buildFromTemplate(menuItems()).popup(owner && !owner.isDestroyed() ? { window: owner } : {});
  });
  ipcMain.on("overlay", (_e, on, by) => setOverlay(!!on, String(by || "voice")));
  ipcMain.on("canvas", (_e, payload) => {
    if (payload && typeof payload === "object" && payload.id != null) canvasArrived(payload);
  });
  ipcMain.on("canvas-close", (_e, id, by) => closeCanvas(String(by || "brain"), false, id));
  ipcMain.on("canvas-reopen", (_e, id) => {
    if (canvasLast && canvasLast.id === id && !canvasShown) canvasArrived(canvasLast);
  });
  ipcMain.on("details-close", () => closeCanvas("button", true));
  ipcMain.on("details-rect", (_e, r) => {
    detailsAt = isRect(r) ? r : null;
    fitCanvas();
  });
  ipcMain.on("canvas-height", (_e, h) => {
    detailsHeight = Math.max(0, Math.ceil(Number(h) || 0));
    fitCanvas();
  });
  ipcMain.on("canvas-speaking", (_e, state) => {
    if (canvasWin && !canvasWin.isDestroyed()) canvasWin.webContents.send("state", state);
  });
  ipcMain.on("canvas-ready", () => {
    canvasReady = true;
    const go = canvasPending;
    canvasPending = null;
    go?.();
  });
  ipcMain.on("canvas-closing", (_e, by) => closeCanvas(by || "click", true));
  ipcMain.on("canvas-closed", () => { if (!canvasShown || canvasShown.closing) canvasGone(); });
  ipcMain.on("canvas-copy", (_e, text) => clipboard.writeText(String(text)));
}

// ---------------------------------------------------------------- from the page (both)

ipcMain.on("connection", (_e, ok) => {
  connected = ok;
  if (!ok) setLight(false);
  updateTray();
});

ipcMain.on("light", (_e, on) => setLight(!!on));

ipcMain.on("voice", (_e, on) => {
  elevenlabs = !!on;
  updateTray();
});

ipcMain.handle("servers", () => SERVERS);
ipcMain.handle("machine", () => os.hostname().replace(/\.local$/, ""));

// ---------------------------------------------------------------- the screen frame

// While the cube's ring is lit, a thin line runs around the edge of every screen: white with a
// dark rim, so it reads on anything. One click-through window per display, above everything, on
// every space. On Windows it follows the overlay switch; on the Mac it has its own (Settings).
const FRAME_HTML = `<!doctype html><html><head><style>
  html, body { margin: 0; height: 100%; background: transparent; overflow: hidden; }
  body::before { content: ""; position: fixed; inset: 0; border: 3px solid rgba(255, 255, 255, 0.92);
    box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.35), 0 0 0 1px rgba(0, 0, 0, 0.35);
    opacity: 0; transition: opacity 0.2s ease-out; }
  body.on::before { opacity: 1; }
</style></head><body></body></html>`;
let frames = [];
let lit = false;
let unlitTimer = null;

const frameWanted = () => (isMac ? settings.frame !== false : overlayShown());

function closeFrames() {
  for (const f of frames) if (!f.isDestroyed()) f.destroy();
  frames = [];
}

function makeFrames() {
  closeFrames();
  for (const d of screen.getAllDisplays()) {
    const f = new BrowserWindow({
      ...d.bounds,
      show: false,
      frame: false,
      transparent: true,
      backgroundColor: "#00000000",
      hasShadow: false,
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      focusable: false,
      skipTaskbar: true,
      enableLargerThanScreen: true,
      ...(isMac ? { type: "panel" } : {}),
    });
    // Windows shrinks a new window to the work area, which put the bottom line at
    // the top of the taskbar. Set the whole screen again so it runs along the edge.
    if (isWindows) f.setBounds(d.bounds);
    f.setIgnoreMouseEvents(true);
    f.setAlwaysOnTop(true, "screen-saver");
    allSpaces(f);
    f.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(FRAME_HTML));
    f.webContents.once("did-finish-load", () => { if (lit) showFrame(f); });
    frames.push(f);
  }
}

function showFrame(f) {
  if (f.isDestroyed() || !frameWanted()) return;
  f.showInactive();
  raise(f);
  f.webContents.executeJavaScript("document.body.classList.add('on')").catch(() => {});
}

function hideFrames() {
  for (const f of frames) if (!f.isDestroyed()) f.webContents.executeJavaScript("document.body.classList.remove('on')").catch(() => {});
  // Hidden once the fade has finished, so nothing sits over the screen while dark.
  clearTimeout(unlitTimer);
  unlitTimer = setTimeout(() => { for (const f of frames) if (!f.isDestroyed()) f.hide(); }, 300);
}

function setLight(on) {
  if (on === lit) return;
  lit = on;
  clearTimeout(unlitTimer);
  if (on) {
    if (!frames.length) makeFrames();
    for (const f of frames) if (!f.webContents.isLoading()) showFrame(f);
  } else hideFrames();
}

// The Mac's switch for the frame changed while the speaker's ring may be lit.
function frameChanged() {
  if (!lit) return;
  if (frameWanted()) { clearTimeout(unlitTimer); for (const f of frames) if (!f.webContents.isLoading()) showFrame(f); }
  else hideFrames();
}

function rebuildFrames() {
  // A display came, went or changed size: start the frames over on the new layout.
  if (!frames.length) return;
  makeFrames();
}

// ---------------------------------------------------------------- computer audio

// A small helper per platform prints 1 or 0 whenever this computer starts or stops
// playing sound; the page passes it to the server, which then won't take that sound
// for him. Mac: the level of a system audio process tap. Windows: the output
// endpoint's peak meter.
function sendAudio() {
  sendPage("computer-audio", audioPlaying);
}

let meter = null;
function startMeter() {
  if (app.isQuitting) return;
  const res = app.isPackaged ? process.resourcesPath : path.join(__dirname, "native");
  const [cmd, args] = isMac
    ? [path.join(res, "audio-playing"), []]
    : ["powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
        "-File", path.join(res, "audio-playing.ps1")]];
  if (isMac && !fs.existsSync(cmd)) return;
  meter = spawn(cmd, args, { stdio: ["ignore", "pipe", "ignore"], windowsHide: true });
  let buf = "";
  meter.stdout.on("data", (d) => {
    buf += d.toString();
    const lines = buf.split(/\r?\n/);
    buf = lines.pop();
    for (const line of lines) {
      if (line.trim() === "1" || line.trim() === "0") {
        audioPlaying = line.trim() === "1";
        sendAudio();
      }
    }
  });
  meter.on("exit", () => { meter = null; audioPlaying = false; sendAudio(); setTimeout(startMeter, 5000); });
}

// ---------------------------------------------------------------- the Mac ear

// mac_ear.py listens for "sunday" on this Mac and defers to the cube: see popup/ear.
// It runs from its own Python environment, made once beside the settings, and
// reaches the brain through the same tunnel as the page.
const EAR_PACKAGES = ["pymicro-wakeword==2.5.0", "numpy", "websockets"];
let ear = null;
let earRetry = 5000;
let earLog = null;

function earLogStream() {
  if (earLog) return earLog;
  const dir = app.getPath("logs");
  fs.mkdirSync(dir, { recursive: true });
  const file = path.join(dir, "ear.log");
  try { if (fs.statSync(file).size > 5 << 20) fs.renameSync(file, file + ".1"); } catch (_) {}
  earLog = fs.createWriteStream(file, { flags: "a" });
  return earLog;
}

function earPython(done) {
  const venv = path.join(app.getPath("userData"), "ear-venv");
  const py = path.join(venv, "bin", "python3");
  const marker = path.join(venv, "sunday-packages.json");
  let ready = false;
  try { ready = fs.readFileSync(marker, "utf8") === JSON.stringify(EAR_PACKAGES) && fs.existsSync(py); } catch (_) {}
  if (ready) return done(py);
  const base = ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"].find((p) => fs.existsSync(p));
  if (!base) { earLogStream().write("no python3 found for the ear\n"); return; }
  earLogStream().write(`making the ear's Python environment with ${base}\n`);
  const setup = spawn("/bin/sh", ["-c",
    `"${base}" -m venv "${venv}" && "${py}" -m pip -q install --disable-pip-version-check ${EAR_PACKAGES.map((p) => `'${p}'`).join(" ")}`],
    { stdio: ["ignore", "pipe", "pipe"] });
  setup.stdout.pipe(earLogStream(), { end: false });
  setup.stderr.pipe(earLogStream(), { end: false });
  setup.on("exit", (code) => {
    if (code === 0) { fs.writeFileSync(marker, JSON.stringify(EAR_PACKAGES)); done(py); }
    else { earLogStream().write(`ear setup failed (${code}); trying again in a minute\n`); setTimeout(startEar, 60000); }
  });
}

function startEar() {
  if (!isMac || app.isQuitting || ear || !settings.ear) return;
  const res = app.isPackaged ? process.resourcesPath : __dirname;
  const helper = app.isPackaged ? path.join(res, "ear-audio") : path.join(__dirname, "native", "ear-audio");
  const script = path.join(res, "ear", "mac_ear.py");
  if (!fs.existsSync(helper) || !fs.existsSync(script)) return;
  earPython((py) => {
    if (ear || app.isQuitting || !settings.ear) return;
    const started = Date.now();
    ear = spawn(py, ["-u", script, helper, path.join(res, "ear", "wake")],
      { stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, SUNDAY_EAR_SERVER: `ws://127.0.0.1:${TUNNEL_PORT}` } });
    ear.stdout.pipe(earLogStream(), { end: false });
    ear.stderr.pipe(earLogStream(), { end: false });
    ear.on("exit", (code) => {
      ear = null;
      earLogStream().write(`ear exited (${code})\n`);
      // A crash right away backs off; one that ran a while comes straight back.
      earRetry = Date.now() - started > 60000 ? 2000 : Math.min(earRetry * 2, 120000);
      if (settings.ear) setTimeout(startEar, earRetry);
    });
  });
}

function setEar(on) {
  settings.ear = on;
  saveSettings();
  if (on) startEar();
  else ear?.kill();
  updateTray();
}

// ---------------------------------------------------------------- tunnel, tray and settings menu

// On the Mac, one SSH connection carries the voice server's port and the phone gateway's, so the
// menu bar app reaches both as this machine.
let tunnel = null;
function openTunnel() {
  if (!isMac || app.isQuitting || !HOST.ssh) return;
  const proc = spawn("/usr/bin/ssh", [
    "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
    "-o", "ConnectTimeout=15",
    "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2",
    "-L", `127.0.0.1:${TUNNEL_PORT}:127.0.0.1:${VOICE_PORT}`,
    "-L", `127.0.0.1:${CAR_TUNNEL_PORT}:127.0.0.1:${CAR_PORT}`, HOST.ssh,
  ], { stdio: "ignore" });
  tunnel = proc;
  // A connect can hang inside the Tailscale SOCKS proxy without ever failing, so
  // ssh stays alive with no local port and the app sits offline. Check the port
  // every 30 seconds and start the tunnel over when nothing answers.
  const check = setInterval(() => {
    if (tunnel !== proc) { clearInterval(check); return; }
    const sock = net.connect(TUNNEL_PORT, "127.0.0.1");
    sock.setTimeout(3000);
    sock.once("connect", () => sock.destroy());
    const dead = () => { sock.destroy(); if (tunnel === proc) proc.kill(); };
    sock.once("error", dead);
    sock.once("timeout", dead);
  }, 30000);
  proc.on("exit", () => {
    clearInterval(check);
    if (tunnel === proc) tunnel = null;
    setTimeout(openTunnel, 5000);
  });
}

// The Windows tray's choices, also behind the deck's Settings button.
function menuItems() {
  return [
    { label: "Natural Voice", type: "checkbox", checked: !!elevenlabs, enabled: connected && elevenlabs !== null,
      click: () => { sendDeck("toggle-voice"); updateTray(); } },
    { type: "separator" },
    { label: "Show Overlay", type: "checkbox", checked: overlayShown(), accelerator: OVERLAY_KEY,
      registerAccelerator: false, click: (item) => setOverlay(item.checked, "tray") },
    { label: "Focus Mode", type: "checkbox", checked: settings.mode === "focus", accelerator: DECK_KEY,
      registerAccelerator: false, click: (item) => {
        if (!overlayShown()) setOverlay(true, "tray");
        sendDeck("toggle-mode", item.checked ? "focus" : "deck");
      } },
    { label: "Hide During Games", type: "checkbox", checked: !!settings.gameHide,
      click: (item) => setGameHide(item.checked) },
    ...(gaming && settings.gameHide ? [{ label: `Game Running: ${gaming.game}`, enabled: false }] : []),
    { label: "Reset Panel Layout", click: () => sendDeck("reset-layout") },
    { type: "separator" },
    { label: "Open at Login", type: "checkbox", checked: app.getLoginItemSettings().openAtLogin,
      click: (item) => app.setLoginItemSettings({ openAtLogin: item.checked }) },
    { type: "separator" },
    { label: "Quit Sunday", click: () => app.quit() },
  ];
}

function updateTray() {
  if (menubar) { menubar.update(); return; }
  if (!tray) return;
  tray.setImage(sunImage(connected ? "idle" : "offline"));
  tray.setToolTip((connected ? "Sunday: Connected" : "Sunday: Not Connected") + (!overlayShown() ? ", Overlay Off" : ""));
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: connected ? "Connected to Sunday" : "Not Connected", enabled: false },
    { type: "separator" },
    ...menuItems(),
  ]));
}

// The Mac's glass (native/glass.m), when it loads.
function loadGlass() {
  try {
    return require(app.isPackaged ? path.join(process.resourcesPath, "glass.node") : path.join(__dirname, "native", "glass.node"));
  } catch (e) {
    console.log(`no Liquid Glass, the popover material instead: ${e.message}`);
    return null;
  }
}

app.on("before-quit", () => {
  app.isQuitting = true; frontWatch?.kill(); tunnel?.kill(); meter?.kill(); ear?.kill(); watcher?.kill();
  globalShortcut.unregisterAll();
});

app.on("second-instance", (_e, argv) => menubar?.opened(argv));

app.whenReady().then(() => {
  loadSettings();
  if (!DEV) {
    openTunnel();
    startMeter();
    startEar();
  }
  if (isMac) {
    app.dock?.hide();
    menubar = require("./menubar.js")({
      settings: () => settings,
      save: saveSettings,
      setEar,
      connected: () => connected,
      audioPlaying: () => audioPlaying,
      sunImage,
      glass: loadGlass(),
      host: HOST,
      voicePort: TUNNEL_PORT,
      carPort: CAR_TUNNEL_PORT,
      frameChanged,
    });
  } else {
    overlayIpc();
    startFrontWatch();
    overlayWas = overlayShown();
    if (!DEV) startGameWatch();
    createDeck();
    createCanvas();
    startKeys();
    tray = new Tray(sunImage(connected ? "idle" : "offline"));
    updateTray();
    nativeTheme.on("updated", () => updateTray());
  }
  makeFrames();
  for (const ev of ["display-added", "display-removed", "display-metrics-changed"]) {
    screen.on(ev, () => {
      rebuildFrames();
      refitDeck();
    });
  }
  if (!DEV && !app.getLoginItemSettings().openAtLogin && !process.argv.includes("--no-login-item")) {
    app.setLoginItemSettings({ openAtLogin: true });
    updateTray();
  }
});

app.on("window-all-closed", (e) => e?.preventDefault?.());
