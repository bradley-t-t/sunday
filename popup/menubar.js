// Sunday on the Mac: its mark in the menu bar, the glass menu that drops from it, and the app that
// menu grows into. One window does both (app.html): as the menu it sits under the mark, over
// everything and on every space, and goes when he clicks elsewhere; as the app it is an ordinary
// window that fills the screen, with Sunday in the Dock and the app switcher until it closes. A
// second small window is the live caption under the mark while he talks to Sunday with the window
// closed. The details of an answer (canvas.html) open inside the app, in a view laid over its
// Details pane. There are no hotkeys and nothing takes over the screen.
//
// The page owns the connection to Sunday. This side places the windows, draws the mark, and asks
// the Pi what the page can't reach itself: the phone gateway (the truck, the jobs) and the voice
// server's own routes, both through the app's SSH tunnel, with the phone key read from the Pi.

const { execFile } = require("child_process");
const path = require("path");
const { app, BrowserWindow, WebContentsView, Tray, Menu, screen, ipcMain, clipboard, systemPreferences } = require("electron");

const MENU_W = 380;
const MENU_MAX_H = 760;
const CAPTION_W = 380;
const GAP = 6;                       // under the menu bar
const APP_MIN_W = 780, APP_MIN_H = 540;
const RADIUS = { menu: 22, app: 26, caption: 20 };
const ANIMATED = new Set(["listening", "thinking", "speaking"]);
const TRUCK_ACTIONS = new Set(["start", "stop", "lock", "unlock", "horn", "status"]);

module.exports = function startMenuBar(ctx) {
  const settings = ctx.settings;
  const glass = ctx.glass;
  let tray = null;
  let win = null;
  let cap = null;
  let mode = "menu";
  let menuH = 480;
  let capH = 72;
  let caption = null;
  let blurHidAt = 0;
  let dockShown = false;

  const reducedMotion = () => {
    try { return !!systemPreferences.getAnimationSettings().prefersReducedMotion; } catch (_) { return false; }
  };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function send(channel, ...data) {
    if (win && !win.isDestroyed()) win.webContents.send(channel, ...data);
  }

  // Real Liquid Glass where macOS has it (native/glass.m), the older popover material where not.
  function material(w, radius) {
    let ok = false;
    try { ok = !!glass?.attach(w.getNativeWindowHandle(), radius); } catch (_) { ok = false; }
    if (!ok) { w.setVibrancy("popover"); w.setBackgroundColor("#00000000"); }
    return ok;
  }

  function everySpace(w, on) {
    w.setVisibleOnAllWorkspaces(on, { visibleOnFullScreen: on, skipTransformProcessType: true });
  }

  // ------------------------------------------------------------------ the mark in the menu bar

  // It moves with the voice: the rays pulse while Sunday hears or speaks and turn while it thinks.
  // It is hollow while the Pi can't be reached and struck through while the microphone is off.
  let trayKind = "idle";
  let trayTimer = null;
  let trayFrame = 0;

  function setTray(kind) {
    trayKind = kind || "idle";
    const k = !ctx.connected() ? "offline" : trayKind;
    clearInterval(trayTimer);
    trayTimer = null;
    trayFrame = 0;
    tray.setImage(ctx.sunImage(k, 0));
    if (ANIMATED.has(k) && !reducedMotion()) {
      trayTimer = setInterval(() => { if (tray && !tray.isDestroyed()) tray.setImage(ctx.sunImage(k, ++trayFrame)); }, 80);
    }
    tray.setToolTip(k === "offline" ? "Sunday: not connected" : k === "muted" ? "Sunday: microphone off" : "Sunday");
  }

  function trayRect() {
    const b = tray?.getBounds();
    if (b && b.width > 0) return b;
    const d = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
    return { x: d.workArea.x + d.workArea.width - 120, y: d.bounds.y, width: 24, height: 24 };
  }

  function under(width, height) {
    const t = trayRect();
    const d = screen.getDisplayMatching(t);
    const wa = d.workArea;
    return {
      x: Math.round(clamp(t.x + t.width / 2 - width / 2, wa.x + GAP, wa.x + wa.width - width - GAP)),
      y: wa.y + GAP,
      width,
      height: Math.round(clamp(height, 80, Math.min(MENU_MAX_H, wa.height - 2 * GAP))),
    };
  }

  // ------------------------------------------------------------------ the window: menu and app

  function createWindow() {
    win = new BrowserWindow({
      ...under(MENU_W, menuH),
      show: false,
      frame: false,
      transparent: true,
      backgroundColor: "#00000000",
      hasShadow: true,
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      acceptFirstMouse: true,
      title: "Sunday",
      webPreferences: { preload: path.join(__dirname, "app-preload.js"), backgroundThrottling: false, spellcheck: false },
    });
    material(win, RADIUS.menu);
    menuFlags();
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("render-process-gone", () => setTimeout(() => { if (win && !win.isDestroyed()) win.reload(); }, 1000));
    win.webContents.on("did-finish-load", () => {
      send("computer-audio", ctx.audioPlaying());
      send("mb:mode", { mode, arriving: false });
    });
    win.on("blur", () => {
      if (mode === "menu" && win.isVisible()) { blurHidAt = Date.now(); hide(); }
    });
    win.on("close", (e) => { if (!app.isQuitting) { e.preventDefault(); hide(); } });
    // Sunday joins the Dock and the app switcher once he is in the app, not while it has only
    // opened by itself for the details of an answer.
    win.on("focus", () => { if (mode === "app") showDock(); });
    win.loadFile("app.html");
  }

  function menuFlags() {
    win.setMinimumSize(1, 1);
    win.setResizable(false);
    win.setMovable(false);
    win.setAlwaysOnTop(true, "pop-up-menu");
    everySpace(win, true);
  }

  function appFlags() {
    win.setAlwaysOnTop(false);
    everySpace(win, false);
    win.setResizable(true);
    win.setMovable(true);
    win.setMinimumSize(APP_MIN_W, APP_MIN_H);
  }

  // The app fills the screen the mark is on, all of it between the menu bar and the Dock.
  function appBounds() {
    const wa = screen.getDisplayMatching(trayRect()).workArea;
    return { x: wa.x, y: wa.y, width: wa.width, height: wa.height };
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

  function showDock() {
    if (dockShown) return;
    dockShown = true;
    app.dock?.show();
  }

  function hideDock() {
    if (!dockShown) return;
    dockShown = false;
    app.dock?.hide();
  }

  function openMenu() {
    if (!win || win.isDestroyed()) return;
    if (win.isVisible() && mode === "app") { app.focus({ steal: true }); win.focus(); return; }
    if (mode !== "menu") { mode = "menu"; menuFlags(); material(win, RADIUS.menu); send("mb:mode", { mode, arriving: false }); }
    win.setBounds(under(MENU_W, menuH));
    if (!win.isVisible()) fadeIn(win);
    win.show();
    app.focus({ steal: true });
    win.focus();
    send("mb:shown", true);
    send("mb:mode", { mode, arriving: true });
    placeCaption();
  }

  function toggle() {
    // The click on the mark that took the menu away is not a click to open it again.
    if (Date.now() - blurHidAt < 350) return;
    if (!win.isVisible()) return openMenu();
    if (mode === "menu" || win.isFocused()) return hide();
    app.focus({ steal: true });
    win.focus();
  }

  function hide() {
    if (!win || win.isDestroyed() || !win.isVisible()) return;
    if (shownDetails && !shownDetails.closing) closeDetails("window closed", true);
    win.hide();
    send("mb:shown", false);
    if (mode === "app") {
      mode = "menu";
      menuFlags();
      material(win, RADIUS.menu);
      send("mb:mode", { mode, arriving: false });
    }
    hideDock();
    placeCaption();
  }

  const pause = (ms) => new Promise((r) => setTimeout(r, ms));

  // The menu grows into the app where it is: its contents step back, the window opens out, and
  // the app's come in.
  async function expand(tab, inactive) {
    if (!win || win.isDestroyed()) return;
    const target = appBounds();
    if (mode === "app") {
      send("mb:mode", { mode, tab, arriving: false });
      if (!win.isVisible()) { inactive ? win.showInactive() : win.show(); send("mb:shown", true); }
      if (inactive) win.moveTop();
      else { app.focus({ steal: true }); win.focus(); }
      return;
    }
    const visible = win.isVisible();
    mode = "app";
    if (!inactive) showDock();
    if (visible) {
      send("mb:leaving");
      await pause(110);
      appFlags();
      material(win, RADIUS.app);
      win.setBounds(target, !reducedMotion());
    } else {
      appFlags();
      material(win, RADIUS.app);
      win.setBounds(target);
    }
    send("mb:mode", { mode, tab });
    if (!visible) {
      fadeIn(win, 180);
      inactive ? win.showInactive() : win.show();
      send("mb:shown", true);
    }
    // Opened by itself (the details of an answer), it comes in front of his windows without
    // taking the keyboard; clicking back into his app puts that app in front again.
    if (inactive) win.moveTop();
    if (!inactive) { app.focus({ steal: true }); win.focus(); }
    glass?.shadow(win.getNativeWindowHandle());
    placeView();
    placeCaption();
  }

  async function collapse() {
    if (!win || win.isDestroyed() || mode !== "app") return;
    if (shownDetails && !shownDetails.closing) closeDetails("back to the menu", true);
    send("mb:leaving");
    await pause(110);
    mode = "menu";
    menuFlags();
    material(win, RADIUS.menu);
    win.setBounds(under(MENU_W, menuH), !reducedMotion());
    send("mb:mode", { mode });
    glass?.shadow(win.getNativeWindowHandle());
    placeView();
  }

  // ------------------------------------------------------------------ the live caption

  function createCaption() {
    cap = new BrowserWindow({
      ...under(CAPTION_W, capH),
      show: false,
      frame: false,
      transparent: true,
      backgroundColor: "#00000000",
      hasShadow: true,
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      focusable: false,
      skipTaskbar: true,
      acceptFirstMouse: true,
      webPreferences: { preload: path.join(__dirname, "app-preload.js"), backgroundThrottling: false, spellcheck: false },
    });
    material(cap, RADIUS.caption);
    cap.setAlwaysOnTop(true, "pop-up-menu");
    everySpace(cap, true);
    cap.webContents.on("will-navigate", (e) => e.preventDefault());
    cap.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    cap.webContents.on("did-finish-load", () => { if (caption) cap.webContents.send("mb:caption", caption); });
    cap.loadFile("live.html");
  }

  function placeCaption() {
    if (!cap || cap.isDestroyed()) return;
    const want = !!caption && settings().live !== false && !win.isVisible();
    if (!want) { if (cap.isVisible()) cap.hide(); return; }
    cap.setBounds(under(CAPTION_W, capH));
    if (!cap.isVisible()) { fadeIn(cap); cap.showInactive(); }
  }

  // ------------------------------------------------------------------ the details of an answer

  let view = null;
  let viewReady = false;
  let viewQueue = [];
  let shownDetails = null;           // the payload on screen, while it is
  let detailsRect = null;
  let autoDetails = false;           // the window opened by itself for these, and he hasn't been to it
  let detailsTimer = null;

  function ensureView() {
    if (view) return;
    view = new WebContentsView({ webPreferences: { preload: path.join(__dirname, "canvas-preload.js"), spellcheck: false } });
    view.setBackgroundColor("#00000000");
    view.setVisible(false);
    view.webContents.on("will-navigate", (e) => e.preventDefault());
    view.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    view.webContents.loadFile(path.join(__dirname, "canvas.html"), { query: { embedded: "1" } });
    view.webContents.on("focus", () => { autoDetails = false; });
    win.contentView.addChildView(view);
  }

  const toView = (channel, payload) => {
    if (viewReady) view.webContents.send(channel, payload);
    else viewQueue.push([channel, payload]);
  };

  function placeView() {
    if (!view) return;
    const on = !!(shownDetails && detailsRect && mode === "app" && win.isVisible());
    if (on) view.setBounds(detailsRect);
    view.setVisible(on);
  }

  function canvasArrived(payload) {
    ensureView();
    const fresh = !shownDetails || shownDetails.id !== payload.id || shownDetails.closing;
    if (shownDetails?.closing) {
      clearTimeout(detailsTimer);
      shownDetails = null;
    }
    toView(shownDetails ? "update" : "show", payload);
    shownDetails = payload;
    if (fresh) {
      send("mb:canvas-report", { id: payload.id, shown: true });
      send("mb:canvas-open", { id: payload.id, open: true, title: payload.title || "" });
    }
    if (!win.isVisible()) { autoDetails = true; expand("details", true); }
    else if (mode === "menu") expand("details", false);
    else send("mb:tab", "details");
    placeView();
  }

  function closeDetails(by, here) {
    if (!shownDetails || shownDetails.closing) return;
    shownDetails.closing = true;
    if (here) send("mb:canvas-closed-here", { id: shownDetails.id, by });
    toView("close", by);
    clearTimeout(detailsTimer);
    detailsTimer = setTimeout(detailsGone, 700);
  }

  function detailsGone() {
    clearTimeout(detailsTimer);
    if (!shownDetails) return;
    const id = shownDetails.id;
    shownDetails = null;
    placeView();
    send("mb:canvas-open", { id, open: false });
    // Opened by itself for these and never touched: it goes with them.
    if (autoDetails && mode === "app" && win.isVisible()) hide();
    else if (mode === "app") send("mb:tab", "home");
    autoDetails = false;
  }

  const fromView = (e) => view && e.sender === view.webContents;
  ipcMain.on("canvas-ready", (e) => {
    if (!fromView(e)) return;
    viewReady = true;
    for (const [ch, p] of viewQueue) view.webContents.send(ch, p);
    viewQueue = [];
  });
  ipcMain.on("canvas-closing", (e, by) => { if (fromView(e)) closeDetails(by || "click", true); });
  ipcMain.on("canvas-closed", (e) => { if (fromView(e) && (!shownDetails || shownDetails.closing)) detailsGone(); });
  ipcMain.on("canvas-copy", (e, text) => { if (fromView(e)) clipboard.writeText(String(text)); });

  ipcMain.on("mb:canvas", (_e, payload) => {
    if (payload && typeof payload === "object" && payload.id != null) canvasArrived(payload);
  });
  ipcMain.on("mb:canvas-close", (_e, id, by) => {
    if (shownDetails && (!id || shownDetails.id === id)) closeDetails(String(by || "brain"), false);
  });
  ipcMain.on("mb:canvas-speaking", (_e, state) => { if (view) toView("state", state); });
  ipcMain.on("mb:details-rect", (_e, r) => {
    detailsRect = r && ["x", "y", "width", "height"].every((k) => Number.isFinite(r[k])) && r.width > 0 && r.height > 0 ? r : null;
    placeView();
  });
  ipcMain.on("mb:details-close", () => closeDetails("button", true));

  // ------------------------------------------------------------------ the Pi

  const host = ctx.host;
  const VOICE = `http://127.0.0.1:${ctx.voicePort}`;
  const CAR = `http://127.0.0.1:${ctx.carPort}/car`;
  let phoneKey = null;
  let keyAsk = null;

  // The phone key, read from the Pi once over SSH and kept in memory only.
  function readKey(fresh) {
    if (phoneKey && !fresh) return Promise.resolve(phoneKey);
    if (keyAsk) return keyAsk;
    keyAsk = new Promise((resolve) => {
      if (!host.ssh) { resolve(null); return; }
      execFile("/usr/bin/ssh", ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host.ssh, "cat ~/voice-assistant/data/phone_key"],
        { timeout: 20000 }, (err, out) => {
          phoneKey = err ? null : String(out).trim() || null;
          resolve(phoneKey);
        });
    }).finally(() => { keyAsk = null; });
    return keyAsk;
  }

  const q = (o) => new URLSearchParams(o).toString();
  const ROUTES = {
    status: () => [`${CAR}/status`, true, 20000],
    routine: () => [`${CAR}/routine/status`, true, 20000],
    jobs: () => [`${CAR}/jobs`, true, 20000],
    jobStop: (a) => /^[A-Za-z0-9_-]{1,40}$/.test(String(a.id)) ? [`${CAR}/jobs/stop?${q({ id: a.id })}`, true, 20000] : null,
    truck: (a) => TRUCK_ACTIONS.has(a.do) ? [`${CAR}/truck?${q({ do: a.do })}`, true, 80000] : null,
    ask: (a) => String(a.text || "").trim() ? [`${VOICE}/phone/text?${q({ text: String(a.text).trim().slice(0, 2000) })}`, true, 95000] : null,
    stop: () => [`${VOICE}/stop`, false, 10000],
    health: () => [`${VOICE}/health`, false, 10000],
  };

  async function fetchPi(url, keyed, timeout, again) {
    const headers = {};
    if (keyed) {
      const key = await readKey(false);
      if (!key) return { ok: false, error: "Couldn’t read Sunday’s key from the Core." };
      headers["X-Sunday-Key"] = key;
    }
    let r;
    try {
      r = await fetch(url, { headers, signal: AbortSignal.timeout(timeout) });
    } catch (e) {
      return { ok: false, error: e?.name === "TimeoutError" ? "The Core didn’t answer in time." : "Can’t reach the Core." };
    }
    if (r.status === 403 && keyed && !again) { await readKey(true); return fetchPi(url, keyed, timeout, true); }
    if (r.status === 403) return { ok: false, error: "The Core refused the key." };
    if (r.status === 404) return { ok: false, error: "The Core doesn’t know this yet." };
    if (r.status === 429) return { ok: false, error: "Too many wrong keys. The Core will let Sunday back in shortly." };
    if (!r.ok) return { ok: false, error: `Sunday failed (HTTP ${r.status}).` };
    try { return { ok: true, data: await r.json() }; } catch (_) { return { ok: false, error: "The Core’s answer wasn’t readable." }; }
  }

  ipcMain.handle("mb:pi", async (_e, kind, args) => {
    const route = Object.hasOwn(ROUTES, kind) ? ROUTES[kind](args || {}) : null;
    if (!route) return { ok: false, error: "Not something Sunday can ask." };
    const out = await fetchPi(...route);
    if (kind === "ask" && out.ok) return { ok: true, data: { said: out.data?.said || "" } };
    return out;
  });

  // ------------------------------------------------------------------ settings

  function current() {
    const s = settings();
    return {
      ear: !!s.ear,
      live: s.live !== false,
      frame: s.frame !== false,
      login: app.getLoginItemSettings().openAtLogin,
      version: app.getVersion(),
    };
  }

  ipcMain.handle("mb:settings", () => current());
  ipcMain.handle("mb:set", (_e, key, value) => {
    const on = !!value;
    if (key === "ear") ctx.setEar(on);
    else if (key === "live") { settings().live = on; ctx.save(); placeCaption(); }
    else if (key === "frame") { settings().frame = on; ctx.save(); ctx.frameChanged(); }
    else if (key === "login") app.setLoginItemSettings({ openAtLogin: on });
    return current();
  });

  // ------------------------------------------------------------------ from the page

  ipcMain.on("mb:size", (_e, h) => {
    const n = Math.ceil(Number(h) || 0);
    if (!n || n === menuH) return;
    menuH = n;
    if (mode === "menu" && win.isVisible()) win.setBounds(under(MENU_W, menuH));
  });
  ipcMain.on("mb:expand", (_e, tab) => expand(String(tab || "home"), false));
  ipcMain.on("mb:collapse", () => collapse());
  ipcMain.on("mb:hide", () => hide());
  ipcMain.on("mb:quit", () => app.quit());
  ipcMain.on("mb:overlay", (_e, on) => (on ? openMenu() : hide()));
  ipcMain.on("mb:tray", (_e, kind) => setTray(String(kind || "idle")));
  ipcMain.on("mb:live", (_e, c) => {
    caption = c && typeof c === "object" ? c : null;
    if (caption && cap && !cap.isDestroyed()) cap.webContents.send("mb:caption", caption);
    placeCaption();
  });
  ipcMain.on("mb:caption-height", (_e, h) => {
    const n = Math.ceil(Number(h) || 0);
    if (!n || n === capH) return;
    capH = n;
    if (cap.isVisible()) cap.setBounds(under(CAPTION_W, capH));
  });
  ipcMain.on("mb:caption-click", () => openMenu());
  // He clicked or typed in the window: it is his now, and stays when the details go.
  ipcMain.on("mb:touched", () => { autoDetails = false; });

  // ------------------------------------------------------------------ the menu bar's own menus

  // While the app is open Sunday owns the menu bar: its own menu, editing, and the window.
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: "Sunday", submenu: [
      { role: "about", label: "About Sunday" },
      { type: "separator" },
      { label: "Settings…", accelerator: "Command+,", click: () => expand("settings", false) },
      { type: "separator" },
      { label: "Back to the Menu Bar", accelerator: "Command+Shift+M", click: () => collapse() },
      { label: "Close Window", accelerator: "Command+W", click: () => hide() },
      { type: "separator" },
      { role: "hide", label: "Hide Sunday" },
      { role: "hideOthers" },
      { role: "unhide" },
      { type: "separator" },
      { role: "quit", label: "Quit Sunday" },
    ] },
    { role: "editMenu" },
    { label: "Go", submenu: [
      ["home", "Home", "1"], ["conversations", "Conversations", "2"], ["details", "Details", "3"], ["activity", "Activity", "4"],
      ["truck", "Truck", "5"], ["settings", "Settings", "6"],
    ].map(([tab, label, key]) => ({ label, accelerator: `Command+${key}`, click: () => expand(tab, false) })) },
  ]));

  // ------------------------------------------------------------------ start

  tray = new Tray(ctx.sunImage("offline", 0));
  tray.setIgnoreDoubleClickEvents(true);
  tray.on("click", toggle);
  tray.on("right-click", toggle);
  createWindow();
  createCaption();
  setTray("idle");
  for (const ev of ["display-added", "display-removed", "display-metrics-changed"]) {
    screen.on(ev, () => {
      if (mode === "menu" && win.isVisible()) win.setBounds(under(MENU_W, menuH));
      if (mode === "app" && win.isVisible()) win.setBounds(appBounds());
      placeCaption();
    });
  }

  return {
    send,
    // The connection came or went: the mark shows it.
    update: () => setTray(trayKind),
    // Another copy was opened: --app[=tab] opens the app, anything else the menu.
    opened(argv) {
      const a = argv.find((x) => x.startsWith("--app"));
      if (a) expand(a.split("=")[1] || "home", false);
      else openMenu();
    },
  };
};
