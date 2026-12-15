// The live mark in the menu bar or the tray, the popup it opens, and the menu on both.

const path = require("path");
const { app, BrowserWindow, Tray, Menu, nativeImage, nativeTheme, powerMonitor, screen, shell, ipcMain, systemPreferences } = require("electron");

const SIZE = 380;                    // the popup is a square
const GAP = 6;                       // from the menu bar or the taskbar
const BAR_CHECK_MS = 5000;           // a new wallpaper can turn the menu bar dark without a word
const isMac = process.platform === "darwin";
const isWindows = process.platform === "win32";
const TALKS = [["local", "Core"], ["grok", "Realtime"], ["elevenlabs", "Natural Realtime"]];
const CHAT_LINK = /^claude:\/\/claude\.ai\/epitaxy\/local_[0-9a-zA-Z_-]+$/;

module.exports = function startMenuBar(ctx) {
  const settings = ctx.settings;
  let tray = null;
  let win = null;
  let blurHidAt = 0;
  let live = { muted: false, elevenlabs: null, talk: null, always: null, connected: false, waiting: [] };

  const reducedMotion = () => {
    try { return !!systemPreferences.getAnimationSettings().prefersReducedMotion; } catch (_) { return false; }
  };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function send(channel, ...data) {
    if (win && !win.isDestroyed()) win.webContents.send(channel, ...data);
  }

  // What the mark is drawn on: the Mac's menu bar goes by the wallpaper, the taskbar by its own
  // setting. At rest the mark keeps turning only on wall power.
  let bar = "";
  function tellBar(again) {
    let dark = null;
    try { dark = isMac ? ctx.ink?.dark() ?? null : nativeTheme.shouldUseDarkColorsForSystemIntegratedUI; } catch (_) { dark = null; }
    const now = `${(dark ?? nativeTheme.shouldUseDarkColors) ? "black" : "white"} ${powerMonitor.isOnBatteryPower() ? "still" : "moving"}`;
    if (now === bar && !again) return;
    bar = now;
    const [on, rest] = now.split(" ");
    send("mb:bar", on, rest === "still");
  }

  function trayRect() {
    const b = tray?.getBounds();
    if (b && b.width > 0) return b;
    const d = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
    const wa = d.workArea;
    return isMac
      ? { x: wa.x + wa.width - 120, y: d.bounds.y, width: 24, height: 24 }
      : { x: wa.x + wa.width - 120, y: wa.y + wa.height, width: 24, height: 24 };
  }

  // By the mark: under it from the menu bar, over it from a taskbar at the bottom of the screen.
  function bounds() {
    const t = trayRect();
    const wa = screen.getDisplayMatching(t).workArea;
    const below = t.y + t.height / 2 < wa.y + wa.height / 2;
    return {
      x: Math.round(clamp(t.x + t.width / 2 - SIZE / 2, wa.x + GAP, wa.x + wa.width - SIZE - GAP)),
      y: below ? wa.y + GAP : wa.y + wa.height - SIZE - GAP,
      width: SIZE,
      height: SIZE,
    };
  }

  const ground = () => (nativeTheme.shouldUseDarkColors ? "#000000" : "#ffffff");

  function createWindow() {
    win = new BrowserWindow({
      ...bounds(),
      show: false,
      frame: false,
      // The Mac's window is cut to the page's rounded square; Windows rounds its own.
      ...(isMac ? { transparent: true, backgroundColor: "#00000000" } : { backgroundColor: ground(), roundedCorners: true }),
      hasShadow: true,
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      acceptFirstMouse: true,
      title: "Sunday",
      webPreferences: { preload: path.join(__dirname, "..", "bridges", "AppBridgeService.js"), backgroundThrottling: false, spellcheck: false },
    });
    win.setAlwaysOnTop(true, "pop-up-menu");
    ctx.allSpaces(win);
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("render-process-gone", () => setTimeout(() => { if (win && !win.isDestroyed()) win.reload(); }, 1000));
    win.webContents.on("did-finish-load", () => {
      send("computer-audio", ctx.audioPlaying());
      send("mb:shown", win.isVisible());
      tellBar(true);
    });
    // Clicking anywhere else closes it.
    win.on("blur", () => { if (win.isVisible()) { blurHidAt = Date.now(); hide(); } });
    win.on("close", (e) => { if (!app.isQuitting) { e.preventDefault(); hide(); } });
    win.loadFile(path.join(__dirname, "..", "..", "views", "popups", "PopupView.html")).catch((e) => console.error("loading the popup failed", e));
  }

  function fadeIn(w, ms = 140) {
    if (reducedMotion()) { w.setOpacity(1); return; }
    const t0 = Date.now();
    w.setOpacity(0);
    const step = () => {
      if (w.isDestroyed()) return;
      const k = Math.min(1, (Date.now() - t0) / ms);
      w.setOpacity(1 - Math.pow(1 - k, 3));
      if (k < 1) setTimeout(step, 16);
    };
    step();
  }

  function open() {
    if (!win || win.isDestroyed()) return;
    if (!win.isVisible()) {
      win.setBounds(bounds());
      fadeIn(win);
      win.show();
      send("mb:shown", true);
    }
    app.focus({ steal: true });
    win.focus();
  }

  function hide() {
    if (!win || win.isDestroyed() || !win.isVisible()) return;
    win.hide();
    send("mb:shown", false);
  }

  function toggle() {
    // The click on the mark that took the popup away is not a click to open it again.
    if (Date.now() - blurHidAt < 350) return;
    if (win.isVisible()) hide();
    else open();
  }

  // Everything that can be switched, on a right click: the popup itself shows only the Reactor.
  function menu() {
    const s = settings(), on = live.connected;
    const tell = (msg) => send("mb:do", msg);
    const waiting = live.waiting.filter((c) => CHAT_LINK.test(c.link));
    return Menu.buildFromTemplate([
      ...waiting.map((c) => ({ label: `Answer “${c.title.slice(0, 48)}”`,
        click: () => shell.openExternal(c.link).catch((e) => console.warn("opening a conversation failed", e)) })),
      ...(waiting.length ? [{ type: "separator" }] : []),
      { label: "Chat With Sunday", click: () => ctx.openChat() },
      { label: "Devices", click: () => ctx.openDevices() },
      { type: "separator" },
      { label: "Microphone", type: "checkbox", checked: !live.muted, enabled: on, click: () => tell({ type: live.muted ? "unmute" : "mute" }) },
      { label: "Always Listening", type: "checkbox", checked: !!live.always, enabled: on && live.always != null, click: () => tell({ type: "always", on: !live.always }) },
      { label: "Natural Voice", type: "checkbox", checked: !!live.elevenlabs, enabled: on && live.elevenlabs != null, click: () => tell({ type: "voice", elevenlabs: !live.elevenlabs }) },
      { label: "Conversation", enabled: on && live.talk != null,
        submenu: TALKS.map(([mode, label]) => ({ label, type: "radio", checked: live.talk === mode, click: () => tell({ type: "talk", mode }) })) },
      { type: "separator" },
      ...(isMac ? [{ label: "Hear Its Name on This Mac", type: "checkbox", checked: !!s.ear, click: () => ctx.setEar(!s.ear) }] : []),
      { label: "Light Around the Screen", type: "checkbox", checked: s.frame !== false, click: () => { s.frame = s.frame === false; ctx.save(); ctx.frameChanged(); } },
      { label: isMac ? "Open at Login" : "Start with Windows", type: "checkbox", checked: app.getLoginItemSettings().openAtLogin,
        click: () => app.setLoginItemSettings({ openAtLogin: !app.getLoginItemSettings().openAtLogin }) },
      { type: "separator" },
      { label: "Quit Sunday", click: () => app.quit() },
    ]);
  }

  ipcMain.on("mb:mark", (_e, pixels, size) => {
    if (!tray || tray.isDestroyed() || pixels?.byteLength !== size * size * 4) return;
    tray.setImage(nativeImage.createFromBitmap(Buffer.from(pixels), { width: size, height: size, scaleFactor: 2 }));
  });
  ipcMain.on("mb:menu-state", (_e, s) => { live = { ...live, ...s }; });
  ipcMain.on("mb:menu", () => menu().popup({ window: win }));
  ipcMain.on("mb:hide", () => hide());
  ipcMain.on("mb:overlay", (_e, on) => (on ? open() : hide()));
  ipcMain.on("mb:stop", () => {
    if (!ctx.voice) return;
    fetch(`${ctx.voice}/stop`, { signal: AbortSignal.timeout(10000) })
      .then((r) => { if (!r.ok) console.warn("stopping failed", r.status); })
      .catch((e) => console.warn("stopping failed", e.message));
  });
  ipcMain.handle("mb:listen", () => ctx.earListen());

  // The Mac's keys for closing and quitting. Windows has no app menu.
  Menu.setApplicationMenu(isMac ? Menu.buildFromTemplate([
    { label: "Sunday", submenu: [
      { role: "about", label: "About Sunday" },
      { type: "separator" },
      { label: "Chat With Sunday", click: () => ctx.openChat() },
      { label: "Devices", click: () => ctx.openDevices() },
      { label: "Close", accelerator: "Command+W", click: () => {
        const focused = BrowserWindow.getFocusedWindow();
        if (focused && focused !== win) focused.close();
        else hide();
      } },
      { role: "quit", label: "Quit Sunday" },
    ] },
    { label: "Edit", submenu: [
      { role: "undo" }, { role: "redo" }, { type: "separator" },
      { role: "cut" }, { role: "copy" }, { role: "paste" }, { role: "selectAll" },
    ] },
  ]) : null);

  tray = new Tray(nativeImage.createEmpty());
  tray.setToolTip("Sunday");
  tray.setIgnoreDoubleClickEvents(true);
  tray.on("click", toggle);
  tray.on("right-click", () => tray.popUpContextMenu(menu()));
  createWindow();
  nativeTheme.on("updated", () => {
    tellBar();
    if (isWindows) win.setBackgroundColor(ground());
  });
  powerMonitor.on("on-battery", () => tellBar());
  powerMonitor.on("on-ac", () => tellBar());
  setInterval(() => tellBar(), BAR_CHECK_MS);
  for (const ev of ["display-added", "display-removed", "display-metrics-changed"]) {
    screen.on(ev, () => { if (win.isVisible()) win.setBounds(bounds()); });
  }

  return { send, open };
};
