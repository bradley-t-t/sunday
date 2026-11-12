// Sunday popup: shows what the speaker hears and says as it happens, and what it
// is still working on. A small glass panel, always on top, shown only while there
// is something to show. It opens at the top center of whichever screen the cursor
// is on, or wherever it was last moved to on that screen, and it can be dragged by
// its bar and resized from any edge or corner.

const { spawn } = require("child_process");
const { app, BrowserWindow, screen, ipcMain, Tray, Menu, nativeImage, nativeTheme } = require("electron");
const fs = require("fs");
const net = require("net");
const os = require("os");
const path = require("path");

const TUNNEL_PORT = 18794;
const SERVERS = process.platform === "darwin"
  // On the Mac a new app needs Local Network permission to reach the LAN, and
  // this Mac's Tailscale is a localhost proxy. An SSH tunnel through the same
  // route `ssh sunday` uses avoids both, at home or away.
  ? [`ws://127.0.0.1:${TUNNEL_PORT}/events`]
  : ["ws://192.0.2.66:8794/events", "ws://100.64.0.1:8794/events"];
const WIDTH = 460;
const TOP_GAP = 12;
const MAX_HEIGHT = 640;           // the cap on a height that follows the content
const MIN_WIDTH = 320;
const MAX_WIDTH = 1200;
const MIN_HEIGHT = 96;

const isMac = process.platform === "darwin";
let win = null;
let tray = null;
let height = 64;                  // the content's own height
let userWidth = null;             // a width or height picked by hand, which the
let userHeight = null;            // content then stops setting
let gesture = null;               // a drag or resize in progress
let connected = false;
let audioPlaying = false;
let elevenlabs = null;   // unknown until the server says

if (!app.requestSingleInstanceLock()) app.quit();
nativeTheme.themeSource = "dark";

// ---------------------------------------------------------------- settings

const settingsFile = () => path.join(app.getPath("userData"), "settings.json");
// places: per display, where the panel was left and any size picked for it,
// relative to that display's work area.
let settings = { ear: true, places: {} };

function loadSettings() {
  try { settings = { ...settings, ...JSON.parse(fs.readFileSync(settingsFile(), "utf8")) }; } catch (_) {}
}

function saveSettings() {
  try { fs.writeFileSync(settingsFile(), JSON.stringify(settings, null, 2)); } catch (_) {}
}

// ---------------------------------------------------------------- the panel

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const displayKey = (d) => `${d.label || d.id} ${d.size.width}x${d.size.height}`;

function displayOf(b) {
  return screen.getDisplayNearestPoint({ x: Math.round(b.x + b.width / 2), y: Math.round(b.y + b.height / 2) });
}

function fit(b, area) {
  // Inside the work area, whatever the screens have done since.
  const width = clamp(b.width, Math.min(MIN_WIDTH, area.width), Math.min(MAX_WIDTH, area.width));
  const height = clamp(b.height, 1, area.height);
  return {
    x: Math.round(clamp(b.x, area.x, area.x + area.width - width)),
    y: Math.round(clamp(b.y, area.y, area.y + area.height - height)),
    width: Math.round(width),
    height: Math.round(height),
  };
}

function setSized(sized) {
  userHeight = sized;
  win.webContents.send("sized", userHeight != null);
}

function placeOnActiveScreen() {
  const display = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
  const area = display.workArea;
  const place = settings.places[displayKey(display)];
  userWidth = place?.width ?? null;
  setSized(place?.height ?? null);
  const width = userWidth ?? WIDTH;
  win.setBounds(fit({
    x: place ? area.x + place.x : area.x + (area.width - width) / 2,
    y: place ? area.y + place.y : area.y + TOP_GAP,
    width,
    height: userHeight ?? height,
  }, area));
}

function remember() {
  // Saved against the screen the panel now sits on.
  const b = win.getBounds();
  const display = displayOf(b);
  const area = display.workArea;
  const fitted = fit(b, area);
  win.setBounds(fitted);
  settings.places[displayKey(display)] = {
    x: fitted.x - area.x, y: fitted.y - area.y,
    width: userWidth, height: userHeight == null ? null : fitted.height,
  };
  if (userHeight != null) userHeight = fitted.height;
  saveSettings();
}

function refit() {
  // A display came, went or changed: pull the panel back onto one.
  if (!win || win.isDestroyed() || !win.isVisible()) return;
  const b = win.getBounds();
  win.setBounds(fit(b, displayOf(b).workArea));
}

function createWindow() {
  if (isMac) app.dock?.hide();
  win = new BrowserWindow({
    width: WIDTH,
    height,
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
    alwaysOnTop: true,
    roundedCorners: true,
    ...(isMac
      ? { transparent: true, vibrancy: "hud", visualEffectState: "active" }
      : { backgroundMaterial: "acrylic", backgroundColor: "#00000000" }),
    webPreferences: { preload: path.join(__dirname, "preload.js") },
  });
  win.setAlwaysOnTop(true, "screen-saver");
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  // Click-through everywhere except over a card or a control: moves are still
  // forwarded so the page can tell when the pointer reaches one.
  win.setIgnoreMouseEvents(true, { forward: true });
  win.loadFile("index.html");
  win.webContents.on("did-finish-load", () => {
    sendAudio();
    win.webContents.send("sized", userHeight != null);
  });
}

function show() {
  if (!win.isVisible()) {
    placeOnActiveScreen();
    win.showInactive();
  }
}

// ---------------------------------------------------------------- from the page

ipcMain.on("activity", (_e, kind) => {
  if (kind === "show") show();
  else if (kind === "hide") {
    if (gesture) { gesture = null; remember(); }
    win.hide();
    win.setIgnoreMouseEvents(true, { forward: true });
  }
});

ipcMain.on("mouse", (_e, over) => {
  if (over) win.setIgnoreMouseEvents(false);
  else win.setIgnoreMouseEvents(true, { forward: true });
});

ipcMain.on("height", (_e, h) => {
  // Until a height is picked by hand, the window is exactly the panel's height.
  height = Math.max(48, Math.min(MAX_HEIGHT, Math.ceil(h)));
  if (win.isVisible() && userHeight == null) {
    const b = win.getBounds();
    win.setBounds({ ...b, height });
  }
});

// A drag by the bar ("move") or a resize from an edge or corner ("n", "se", ...).
// The page says when it starts, moves and ends; the cursor is read here, in the
// same coordinates the window is placed in.
ipcMain.on("gesture-start", (_e, edge) => {
  if (!win.isVisible()) return;
  const bounds = win.getBounds();
  gesture = { edge, cursor: screen.getCursorScreenPoint(), bounds, area: displayOf(bounds).workArea };
});

ipcMain.on("gesture-move", () => {
  if (!gesture) return;
  const { edge, cursor, bounds: b, area } = gesture;
  const now = screen.getCursorScreenPoint();
  const dx = now.x - cursor.x, dy = now.y - cursor.y;
  // A height still following the content keeps following it mid-gesture.
  let { x, y, width } = b, h = userHeight ?? height;
  if (edge === "move") {
    win.setBounds({ x: x + dx, y: y + dy, width, height: h });
    return;
  }
  const maxW = Math.min(MAX_WIDTH, area.width), maxH = area.height;
  if (edge.includes("e")) width = clamp(b.width + dx, MIN_WIDTH, maxW);
  if (edge.includes("w")) { width = clamp(b.width - dx, MIN_WIDTH, maxW); x = b.x + b.width - width; }
  if (edge.includes("s")) h = clamp(b.height + dy, MIN_HEIGHT, maxH);
  if (edge.includes("n")) { h = clamp(b.height - dy, MIN_HEIGHT, maxH); y = b.y + b.height - h; }
  if (edge.includes("e") || edge.includes("w")) userWidth = width;
  if (edge.includes("n") || edge.includes("s")) {
    if (userHeight == null) setSized(h);
    userHeight = h;
  }
  win.setBounds({ x, y, width, height: h });
});

ipcMain.on("gesture-end", () => {
  if (!gesture) return;
  gesture = null;
  remember();
});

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

// While the cube's ring is lit, a blue line runs around the edge of every screen.
// One click-through window per display, above everything, on every space.
const FRAME_HTML = `<!doctype html><html><head><style>
  html, body { margin: 0; height: 100%; background: transparent; overflow: hidden; }
  body::before { content: ""; position: fixed; inset: 0; border: 3px solid #5ab0ff;
    box-shadow: inset 0 0 18px 2px rgba(90, 176, 255, 0.55);
    opacity: 0; transition: opacity 0.25s ease; }
  body.on::before { opacity: 1; }
</style></head><body></body></html>`;
let frames = [];
let lit = false;
let unlitTimer = null;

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
    f.setIgnoreMouseEvents(true);
    f.setAlwaysOnTop(true, "screen-saver");
    f.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    f.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(FRAME_HTML));
    f.webContents.once("did-finish-load", () => { if (lit) showFrame(f); });
    frames.push(f);
  }
}

function showFrame(f) {
  if (f.isDestroyed()) return;
  f.showInactive();
  f.webContents.executeJavaScript("document.body.classList.add('on')").catch(() => {});
}

function setLight(on) {
  if (on === lit) return;
  lit = on;
  clearTimeout(unlitTimer);
  if (on) {
    if (!frames.length) makeFrames();
    for (const f of frames) if (!f.webContents.isLoading()) showFrame(f);
  } else {
    for (const f of frames) if (!f.isDestroyed()) f.webContents.executeJavaScript("document.body.classList.remove('on')").catch(() => {});
    // Hidden once the fade has finished, so nothing sits over the screen while dark.
    unlitTimer = setTimeout(() => { for (const f of frames) if (!f.isDestroyed()) f.hide(); }, 300);
  }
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
  if (win && !win.isDestroyed()) win.webContents.send("computer-audio", audioPlaying);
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

// ---------------------------------------------------------------- tunnel and tray

let tunnel = null;
function openTunnel() {
  if (!isMac || app.isQuitting) return;
  const proc = spawn("/usr/bin/ssh", [
    "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
    "-o", "ConnectTimeout=15",
    "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2",
    "-L", `127.0.0.1:${TUNNEL_PORT}:127.0.0.1:8794`, "sunday",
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

function trayIcon() {
  // A plain ring, drawn here so the app ships no image files.
  const size = 32;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}">
    <circle cx="16" cy="16" r="9" fill="none" stroke="#000" stroke-width="3" ${connected ? "" : 'stroke-dasharray="4 4"'}/></svg>`;
  const img = nativeImage.createFromDataURL("data:image/svg+xml;base64," + Buffer.from(svg).toString("base64"));
  const sized = img.resize({ width: 18, height: 18 });
  if (isMac) sized.setTemplateImage(true);
  return sized;
}

function updateTray() {
  if (!tray) return;
  tray.setImage(trayIcon());
  const login = app.getLoginItemSettings().openAtLogin;
  tray.setToolTip(connected ? "Sunday: Connected" : "Sunday: Not Connected");
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: connected ? "Connected to Sunday" : "Not Connected", enabled: false },
    { type: "separator" },
    ...(isMac ? [{ label: "Listen on This Mac", type: "checkbox", checked: !!settings.ear,
      click: (item) => setEar(item.checked) }] : []),
    { label: "ElevenLabs Voice", type: "checkbox", checked: !!elevenlabs, enabled: connected && elevenlabs !== null,
      click: () => { if (win && !win.isDestroyed()) win.webContents.send("toggle-voice"); updateTray(); } },
    { type: "separator" },
    { label: "Show Last Exchange", click: () => win.webContents.send("replay") },
    { label: "Open at Login", type: "checkbox", checked: login,
      click: (item) => app.setLoginItemSettings({ openAtLogin: item.checked }) },
    { type: "separator" },
    { label: "Quit Sunday", click: () => app.quit() },
  ]));
}

app.on("before-quit", () => { app.isQuitting = true; tunnel?.kill(); meter?.kill(); ear?.kill(); });

app.whenReady().then(() => {
  loadSettings();
  openTunnel();
  startMeter();
  startEar();
  createWindow();
  tray = new Tray(trayIcon());
  updateTray();
  makeFrames();
  for (const ev of ["display-added", "display-removed", "display-metrics-changed"]) {
    screen.on(ev, () => { rebuildFrames(); refit(); });
  }
  if (!app.getLoginItemSettings().openAtLogin && !process.argv.includes("--no-login-item")) {
    app.setLoginItemSettings({ openAtLogin: true });
    updateTray();
  }
});

app.on("window-all-closed", (e) => e?.preventDefault?.());
