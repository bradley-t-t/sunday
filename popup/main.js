// Sunday's desktop app: one popup from its mark, in the menu bar on the Mac and in the notification
// area on Windows, with everything Sunday in it (services/menu-bars/MenuBarService.js, views/popups/PopupView.html), and a live caption beside
// the mark while he talks to Sunday with the popup closed. This process keeps the audio meter, the
// screen frame and, on the Mac, the SSH tunnel to the Core and the ear.

const { spawn } = require("child_process");
const { app, BrowserWindow, screen, ipcMain, nativeImage, nativeTheme } = require("electron");
const fs = require("fs");
const net = require("net");
const os = require("os");
const path = require("path");

const TUNNEL_PORT = 18794;
const CAR_TUNNEL_PORT = 18795;
// SUNDAY_EVENTS points a development copy at another events server. It keeps its own settings
// and leaves the tunnel, the ear, the meter and the login item to the installed app.
const DEV = process.env.SUNDAY_EVENTS || "";
// Where the voice server is: `host` in the owner's profile (server/constants/profiles/mtoaConfig.py), read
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
    } catch (e) {     // not there or not readable: try the next
      if (e.code !== "ENOENT") console.warn(`couldn't read ${file}: ${e.message}`);
    }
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
let menubar = null;       // the popup and its mark (services/menu-bars/MenuBarService.js)
let connected = false;
let audioPlaying = false;

if (DEV) app.setPath("userData", path.join(app.getPath("temp"), "sunday-dev"));
if (!app.requestSingleInstanceLock()) app.quit();
// Light or dark, as the system is: every page follows prefers-color-scheme.
nativeTheme.themeSource = "system";

// ---------------------------------------------------------------- settings

const settingsFile = () => path.join(app.getPath("userData"), "settings.json");
// ear: listen for "Sunday" on this Mac. live: the caption beside the mark while he talks to Sunday.
// frame: the line round the screen while the speaker listens.
let settings = { ear: true, live: true, frame: true };

function loadSettings() {
  try { settings = { ...settings, ...JSON.parse(fs.readFileSync(settingsFile(), "utf8")) }; } catch (e) {
    if (e.code !== "ENOENT") console.error("reading the settings failed", e);
  }
}

function saveSettings() {
  try { fs.writeFileSync(settingsFile(), JSON.stringify(settings, null, 2)); } catch (e) { console.error("saving the settings failed", e); }
}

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

// ---------------------------------------------------------------- windows over everything

function allSpaces(w) {
  if (isMac) w.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
}

// Windows lets the taskbar, once used, cover even a topmost window, so the frame takes the top
// again whenever it appears.
function raise(w) {
  if (isWindows && !w.isDestroyed()) w.setAlwaysOnTop(true, "screen-saver");
}

// ---------------------------------------------------------------- from the page

ipcMain.on("connection", (_e, ok) => {
  connected = ok;
  if (!ok) setLight(false);
  updateTray();
});

ipcMain.on("light", (_e, on) => setLight(!!on));

ipcMain.handle("servers", () => SERVERS);
ipcMain.handle("machine", () => os.hostname().replace(/\.local$/, ""));

// ---------------------------------------------------------------- the screen frame

// While the cube's ring is lit, a thin line runs around the edge of every screen: white with a
// dark rim, so it reads on anything. One click-through window per display, above everything, on
// every space, while the switch for it in Settings is on.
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

const frameWanted = () => settings.frame !== false;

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
    // Windows shrinks a new window to the work area, which would leave the bottom line along
    // the top of the taskbar: set the whole screen again so it runs along the edge.
    if (isWindows) f.setBounds(d.bounds);
    f.setIgnoreMouseEvents(true);
    f.setAlwaysOnTop(true, "screen-saver");
    allSpaces(f);
    f.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(FRAME_HTML)).catch((e) => console.error("loading the screen frame failed", e));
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

function showFrames() {
  for (const f of frames) if (!f.webContents.isLoading()) showFrame(f);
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
    showFrames();
  } else hideFrames();
}

// The Mac's switch for the frame changed while the speaker's ring may be lit.
function frameChanged() {
  if (!lit) return;
  if (frameWanted()) { clearTimeout(unlitTimer); showFrames(); }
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
  menubar?.send("computer-audio", audioPlaying);
}

let meter = null;
function startMeter() {
  if (app.isQuitting) return;
  const res = app.isPackaged ? process.resourcesPath : path.join(__dirname, "services", "audio");
  const [cmd, args] = isMac
    ? [path.join(res, app.isPackaged ? "audio-playing" : "AudioPlayingService"), []]
    : ["powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
        "-File", path.join(res, app.isPackaged ? "audio-playing.ps1" : "AudioPlayingService.ps1")]];
  if (isMac && !fs.existsSync(cmd)) return;
  meter = spawn(cmd, args, { stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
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
  meter.stderr.on("data", (d) => console.error(d.toString().trimEnd()));
  const proc = meter;
  const again = () => { meter = null; audioPlaying = false; sendAudio(); setTimeout(startMeter, 5000); };
  proc.on("exit", again);
  // One that never started (no pid) has no "exit", so it is tried again from here.
  proc.on("error", (e) => { console.error("the audio meter failed", e); if (!proc.pid) again(); });
}

// ---------------------------------------------------------------- the Mac ear

// MacEarService.py listens for "sunday" on this Mac and defers to the cube: see popup/services/ears.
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
  earLog.on("error", (e) => console.error("writing ear.log failed", e));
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
    if (code === 0) {
      try { fs.writeFileSync(marker, JSON.stringify(EAR_PACKAGES)); } catch (e) { earLogStream().write(`ear setup marker not written: ${e.stack}\n`); }
      done(py);
    }
    else { earLogStream().write(`ear setup failed (${code}); trying again in a minute\n`); setTimeout(startEar, 60000); }
  });
  setup.on("error", (e) => {
    earLogStream().write(`ear setup failed: ${e.stack}\n`);
    if (!setup.pid) setTimeout(startEar, 60000);
  });
}

function startEar() {
  if (!isMac || app.isQuitting || ear || !settings.ear) return;
  const res = app.isPackaged ? process.resourcesPath : __dirname;
  const helper = app.isPackaged ? path.join(res, "ear-audio") : path.join(__dirname, "services", "ears", "EarAudioService");
  const script = app.isPackaged ? path.join(res, "ear", "mac_ear.py") : path.join(__dirname, "services", "ears", "MacEarService.py");
  const wakeDir = app.isPackaged ? path.join(res, "ear", "wake") : path.join(__dirname, "constants", "wake-words");
  if (!fs.existsSync(helper) || !fs.existsSync(script)) return;
  earPython((py) => {
    if (ear || app.isQuitting || !settings.ear) return;
    const started = Date.now();
    ear = spawn(py, ["-u", script, helper, wakeDir],
      { stdio: ["pipe", "pipe", "pipe"], env: { ...process.env, SUNDAY_EAR_SERVER: `ws://127.0.0.1:${TUNNEL_PORT}` } });
    ear.stdin.on("error", () => {});
    ear.stdout.pipe(earLogStream(), { end: false });
    ear.stderr.pipe(earLogStream(), { end: false });
    const proc = ear;
    const again = () => {
      ear = null;
      // A crash right away backs off; one that ran a while comes straight back.
      earRetry = Date.now() - started > 60000 ? 2000 : Math.min(earRetry * 2, 120000);
      if (settings.ear) setTimeout(startEar, earRetry);
    };
    proc.on("exit", (code) => { earLogStream().write(`ear exited (${code})\n`); again(); });
    proc.on("error", (e) => { earLogStream().write(`ear failed: ${e.stack}\n`); if (!proc.pid) again(); });
  });
}

// The popup's mic button: the ear starts listening as if it had heard "Sunday". False when this
// computer has no ear (Windows, or listening here turned off).
function earListen() {
  if (!ear || !ear.stdin.writable) return false;
  ear.stdin.write("listen\n");
  return true;
}

function setEar(on) {
  settings.ear = on;
  saveSettings();
  if (on) startEar();
  else ear?.kill();
  updateTray();
}

// ---------------------------------------------------------------- the tunnel (the Mac)

// On the Mac, one SSH connection carries the voice server's port and the phone gateway's, so the
// popup reaches both as this machine. Windows reaches them directly over the tailnet.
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
  const again = () => {
    clearInterval(check);
    if (tunnel === proc) tunnel = null;
    setTimeout(openTunnel, 5000);
  };
  proc.on("exit", again);
  proc.on("error", (e) => { console.error("the tunnel failed", e); if (!proc.pid) again(); });
}

function updateTray() {
  menubar?.update();
}

// The Mac's glass (services/windows/GlassService.m), when it loads.
function loadGlass() {
  try {
    return require(app.isPackaged ? path.join(process.resourcesPath, "glass.node") : path.join(__dirname, "services", "windows", "GlassService.node"));
  } catch (e) {
    console.log(`no Liquid Glass, the popover material instead: ${e.message}`);
    return null;
  }
}

app.on("before-quit", () => {
  app.isQuitting = true; tunnel?.kill(); meter?.kill(); ear?.kill();
});

app.on("second-instance", (_e, argv) => menubar?.opened(argv));

app.whenReady().then(() => {
  loadSettings();
  if (!DEV) {
    openTunnel();
    startMeter();
    startEar();
  }
  app.dock?.hide();
  // The Mac reaches the Core through the tunnel; Windows over the tailnet, the phone gateway
  // through the Core's own address.
  const direct = HOST.tailnet_ip || HOST.lan_ip;
  menubar = require("./services/menu-bars/MenuBarService.js")({
    settings: () => settings,
    save: saveSettings,
    setEar,
    earListen,
    connected: () => connected,
    audioPlaying: () => audioPlaying,
    sunImage,
    moving: MOVING,
    allSpaces,
    glass: isMac ? loadGlass() : null,
    host: HOST,
    ssh: isWindows ? path.join(process.env.SystemRoot || "C:\\Windows", "System32", "OpenSSH", "ssh.exe") : "/usr/bin/ssh",
    voice: isMac ? `http://127.0.0.1:${TUNNEL_PORT}` : direct ? `http://${direct}:${VOICE_PORT}` : "",
    car: isMac ? `http://127.0.0.1:${CAR_TUNNEL_PORT}/car` : HOST.url ? `${HOST.url.replace(/\/$/, "")}/car` : "",
    frameChanged,
  });
  nativeTheme.on("updated", () => updateTray());
  makeFrames();
  for (const ev of ["display-added", "display-removed", "display-metrics-changed"]) {
    screen.on(ev, () => rebuildFrames());
  }
  if (!DEV && !app.getLoginItemSettings().openAtLogin && !process.argv.includes("--no-login-item")) {
    app.setLoginItemSettings({ openAtLogin: true });
    updateTray();
  }
}).catch((e) => console.error("starting up failed", e));

app.on("window-all-closed", (e) => e?.preventDefault?.());
