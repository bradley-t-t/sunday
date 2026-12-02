// Sunday on a computer: its mark in the menu bar (the Mac) or the notification area (Windows), and
// the popup that opens from it with everything Sunday in it (views/popups/PopupView.html). The popup sits by the mark,
// over everything, and goes when he clicks elsewhere; it widens for the details of an answer
// (views/details/DetailsView.html, in a view laid over its Details page). A second small window is the live caption
// by the mark while he talks to Sunday with the popup closed. There is no other window, no Dock
// icon and no hotkey.
//
// The page owns the connection to Sunday. This side places the windows, draws the mark, and asks
// the Core what the page can't reach itself: the phone gateway (the truck, the jobs) and the voice
// server's own routes, through the Mac's SSH tunnel or, on Windows, over the tailnet, with the
// phone key read from the Core over SSH.

const { execFile } = require("child_process");
const path = require("path");
const { app, BrowserWindow, WebContentsView, Tray, Menu, screen, ipcMain, clipboard, systemPreferences, session, shell } = require("electron");

const POP_W = 400;                   // the popup
const WIDE_W = 680;                  // the popup while it shows the details of an answer
const POP_MAX_H = 640;
const CAPTION_W = 380;
const GAP = 6;                       // from the menu bar or the taskbar
const RADIUS = { pop: 22, caption: 20 };
const TRUCK_ACTIONS = new Set(["start", "stop", "lock", "unlock", "horn", "status"]);
const isMac = process.platform === "darwin";
const isWindows = process.platform === "win32";

module.exports = function startMenuBar(ctx) {
  const settings = ctx.settings;
  const glass = ctx.glass;
  let tray = null;
  let win = null;
  let cap = null;
  let wide = false;
  let capH = 72;
  let caption = null;
  let blurHidAt = 0;

  const reducedMotion = () => {
    try { return !!systemPreferences.getAnimationSettings().prefersReducedMotion; } catch (_) { return false; }
  };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function send(channel, ...data) {
    if (win && !win.isDestroyed()) win.webContents.send(channel, ...data);
  }

  // The platform's own glass: Liquid Glass where macOS has it (services/windows/GlassService.m), the older popover
  // material where not, and acrylic on Windows (set as the window is made).
  function material(w, radius) {
    if (!isMac) return false;
    let ok = false;
    try { ok = !!glass?.attach(w.getNativeWindowHandle(), radius); } catch (_) { ok = false; }
    if (!ok) { w.setVibrancy("popover"); w.setBackgroundColor("#00000000"); }
    return ok;
  }

  const surface = isMac
    ? { transparent: true, backgroundColor: "#00000000" }
    : { backgroundMaterial: "acrylic", backgroundColor: "#00000000", roundedCorners: true };

  // Nothing Sunday shows navigates away or opens a window of its own.
  function stayPut(contents) {
    contents.on("will-navigate", (e) => e.preventDefault());
    contents.setWindowOpenHandler(() => ({ action: "deny" }));
  }

  // The popup and the caption: frameless and fixed, on the platform's glass, over everything on
  // every space.
  function glassWindow(bounds, radius, extra) {
    const w = new BrowserWindow({
      ...bounds,
      show: false,
      frame: false,
      ...surface,
      hasShadow: true,
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      acceptFirstMouse: true,
      ...extra,
      webPreferences: { preload: path.join(__dirname, "..", "bridges", "AppBridgeService.js"), backgroundThrottling: false, spellcheck: false },
    });
    material(w, radius);
    w.setAlwaysOnTop(true, "pop-up-menu");
    ctx.allSpaces(w);
    stayPut(w.webContents);
    return w;
  }

  // ------------------------------------------------------------------ the mark

  // It moves with the voice: the rays pulse while Sunday hears or speaks and turn while it thinks.
  // It is hollow while the Core can't be reached and struck through while the microphone is off.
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
    if (ctx.moving.has(k) && !reducedMotion()) {
      trayTimer = setInterval(() => { if (tray && !tray.isDestroyed()) tray.setImage(ctx.sunImage(k, ++trayFrame)); }, 80);
    }
    tray.setToolTip(k === "offline" ? "Sunday: not connected" : k === "muted" ? "Sunday: microphone off" : "Sunday");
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
  function byMark(width, height) {
    const t = trayRect();
    const d = screen.getDisplayMatching(t);
    const wa = d.workArea;
    const h = Math.round(clamp(height, 80, wa.height - 2 * GAP));
    const below = t.y + t.height / 2 < wa.y + wa.height / 2;
    return {
      x: Math.round(clamp(t.x + t.width / 2 - width / 2, wa.x + GAP, wa.x + wa.width - width - GAP)),
      y: below ? wa.y + GAP : wa.y + wa.height - h - GAP,
      width,
      height: h,
    };
  }

  const popBounds = () => byMark(wide ? WIDE_W : POP_W, POP_MAX_H);

  // ------------------------------------------------------------------ the popup

  function createWindow() {
    win = glassWindow(popBounds(), RADIUS.pop, { title: "Sunday" });
    win.webContents.on("render-process-gone", () => setTimeout(() => { if (win && !win.isDestroyed()) win.reload(); }, 1000));
    win.webContents.on("did-finish-load", () => send("computer-audio", ctx.audioPlaying()));
    // Clicking anywhere else closes it, unless it opened by itself for the details of an answer
    // and he hasn't been to it.
    win.on("blur", () => {
      if (win.isVisible() && !autoDetails) { blurHidAt = Date.now(); hide(); }
    });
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

  // Opened by itself (the details of an answer), it comes up without taking the keyboard.
  function open(tab, inactive) {
    if (!win || win.isDestroyed()) return;
    if (tab) send("mb:tab", tab);
    if (!win.isVisible()) {
      win.setBounds(popBounds());
      fadeIn(win);
      if (inactive) win.showInactive();
      else win.show();
      send("mb:shown", true);
    }
    if (inactive) win.moveTop();
    else {
      autoDetails = false;
      app.focus({ steal: true });
      win.focus();
    }
    placeCaption();
  }

  function toggle() {
    // The click on the mark that took the popup away is not a click to open it again.
    if (Date.now() - blurHidAt < 350) return;
    if (win.isVisible() && (win.isFocused() || !autoDetails)) return hide();
    open(null, false);
  }

  function hide() {
    if (!win || win.isDestroyed() || !win.isVisible()) return;
    if (shownDetails && !shownDetails.closing) closeDetails("window closed", true);
    win.hide();
    send("mb:shown", false);
    placeCaption();
  }

  // The details widen it where it stands, and it narrows again when they go.
  function setWide(on) {
    if (on === wide) return;
    wide = on;
    if (win.isVisible()) win.setBounds(popBounds(), isMac && !reducedMotion());
  }

  // ------------------------------------------------------------------ the live caption

  function createCaption() {
    cap = glassWindow(byMark(CAPTION_W, capH), RADIUS.caption, { focusable: false });
    cap.webContents.on("did-finish-load", () => { if (caption) cap.webContents.send("mb:caption", caption); });
    cap.loadFile(path.join(__dirname, "..", "..", "views", "captions", "CaptionView.html")).catch((e) => console.error("loading the caption failed", e));
  }

  function placeCaption() {
    if (!cap || cap.isDestroyed()) return;
    const want = !!caption && settings().live !== false && !win.isVisible();
    if (!want) { if (cap.isVisible()) cap.hide(); return; }
    cap.setBounds(byMark(CAPTION_W, capH));
    if (!cap.isVisible()) { fadeIn(cap); cap.showInactive(); }
  }

  // ------------------------------------------------------------------ the details of an answer

  let view = null;
  let viewReady = false;
  let viewQueue = [];
  let shownDetails = null;           // the payload on screen, while it is
  let detailsRect = null;
  let autoDetails = false;           // the popup opened by itself for these, and he hasn't been to it
  let detailsTimer = null;

  function ensureView() {
    if (view) return;
    view = new WebContentsView({ webPreferences: { preload: path.join(__dirname, "..", "bridges", "CanvasBridgeService.js"), spellcheck: false } });
    view.setBackgroundColor("#00000000");
    view.setVisible(false);
    stayPut(view.webContents);
    view.webContents.loadFile(path.join(__dirname, "..", "..", "views", "details", "DetailsView.html")).catch((e) => console.error("loading the details failed", e));
    view.webContents.on("focus", () => { autoDetails = false; });
    win.contentView.addChildView(view);
  }

  const toView = (channel, payload) => {
    if (viewReady) view.webContents.send(channel, payload);
    else viewQueue.push([channel, payload]);
  };

  function placeView() {
    if (!view) return;
    const on = !!(shownDetails && detailsRect && win.isVisible());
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
    if (!win.isVisible()) { autoDetails = true; wide = true; open("details", true); }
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
    if (autoDetails && win.isVisible()) hide();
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
  const VOICE = ctx.voice;
  const CAR = ctx.car;
  let phoneKey = null;
  let keyAsk = null;

  function askCore(command, timeout, done) {
    return execFile(ctx.ssh, ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host.ssh, command],
      { timeout, windowsHide: true }, done);
  }

  // The phone key, read from the Pi once over SSH and kept in memory only.
  function readKey(fresh) {
    if (phoneKey && !fresh) return Promise.resolve(phoneKey);
    if (keyAsk) return keyAsk;
    keyAsk = new Promise((resolve) => {
      if (!host.ssh) { resolve(null); return; }
      askCore("cat ~/voice-assistant/data/phone_key", 20000, (err, out) => {
        if (err) console.warn("reading the phone key failed", err.message);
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
    ask: (a) => String(a.text || "").trim() ? [`${VOICE}/phone/text?${q({ text: String(a.text).trim().slice(0, 2000), chat: "1" })}`, true, 95000] : null,
    stop: () => [`${VOICE}/stop`, false, 10000],
    health: () => [`${VOICE}/health`, false, 10000],
    history: () => [`${VOICE}/chats/history`, false, 100000],
    chatLog: (a) => /^[0-9A-Za-z-]{8,64}$/.test(String(a.id)) && ["core", "desk", "pc"].includes(a.on) ? [`${VOICE}/chats/log?${q({ id: a.id, on: a.on })}`, false, 70000] : null,
    routines: () => [`${VOICE}/routines`, false, 30000],
    routineLog: (a) => /^[A-Za-z0-9:_.-]{1,80}$/.test(String(a.id)) ? [`${VOICE}/routines/log?${q({ id: a.id })}`, false, 20000] : null,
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
      if (e?.name !== "TimeoutError") console.warn("reaching the Core failed", url.split("?")[0], e);
      return { ok: false, error: e?.name === "TimeoutError" ? "The Core didn’t answer in time." : "Can’t reach the Core." };
    }
    if (r.status === 403 && keyed && !again) { await readKey(true); return fetchPi(url, keyed, timeout, true); }
    if (r.status === 403) return { ok: false, error: "The Core refused the key." };
    if (r.status === 404) return { ok: false, error: "The Core doesn’t know this yet." };
    if (r.status === 429) return { ok: false, error: "Too many wrong keys. The Core will let Sunday back in shortly." };
    if (!r.ok) return { ok: false, error: `Sunday failed (HTTP ${r.status}).` };
    try { return { ok: true, data: await r.json() }; } catch (e) {
      console.warn("reading the Core's answer failed", url.split("?")[0], e);
      return { ok: false, error: "The Core’s answer wasn’t readable." };
    }
  }

  ipcMain.handle("mb:pi", async (_e, kind, args) => {
    const route = Object.hasOwn(ROUTES, kind) ? ROUTES[kind](args || {}) : null;
    if (!route) return { ok: false, error: "Not something Sunday can ask." };
    if (!VOICE || !CAR) return { ok: false, error: "This computer doesn’t know where the Core is." };
    const out = await fetchPi(...route);
    if (kind === "ask" && out.ok) return { ok: true, data: { said: out.data?.said || "" } };
    return out;
  });

  // ------------------------------------------------------------------ the chats on claude.ai

  // The chats he has in the Claude app's chat (not the Code sessions, which the Core reads off
  // each machine) live on claude.ai, so Sunday reads their list there with his own sign-in, made
  // once in a window of its own and kept in its own cookie jar. Nothing is read but the list and,
  // for the one he opens on the Conversations page, the whole of it.
  const CLAUDE = "https://claude.ai";
  const PART = "persist:sunday-chats";
  let chatJar = null;
  function jar() {
    if (!chatJar) {
      chatJar = session.fromPartition(PART);
      // A plain Chrome name, so the site treats the sign-in window and the reads alike.
      chatJar.setUserAgent(chatJar.getUserAgent().replace(/\s(Electron|Sunday)\/\S+/g, ""));
    }
    return chatJar;
  }

  class SignIn extends Error {}
  async function claudeJSON(path) {
    const r = await jar().fetch(CLAUDE + path, { headers: { accept: "application/json" }, signal: AbortSignal.timeout(20000) });
    if (r.status === 401 || r.status === 403) throw new SignIn("signin");
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  let orgsSeen = null;
  async function chatOrgs() {
    const orgs = await claudeJSON("/api/organizations");
    const list = (Array.isArray(orgs) ? orgs : []).filter((o) => o && o.uuid &&
      (!Array.isArray(o.capabilities) || o.capabilities.includes("chat")));
    orgsSeen = list.map((o) => o.uuid);
    return list;
  }

  ipcMain.handle("mb:webchats", async () => {
    try {
      const out = [];
      for (const o of (await chatOrgs()).slice(0, 4)) {
        const items = await claudeJSON(`/api/organizations/${o.uuid}/chat_conversations?limit=200`);
        for (const c of (Array.isArray(items) ? items : items?.data || [])) {
          if (!c || !/^[0-9a-f-]{36}$/i.test(String(c.uuid))) continue;
          out.push({
            id: `chat-${c.uuid}`, uuid: c.uuid, org: o.uuid, title: String(c.name || "").trim() || "Untitled",
            summary: String(c.summary || "").replace(/\s+/g, " ").slice(0, 300),
            at: Date.parse(c.updated_at) || 0, created: Date.parse(c.created_at) || 0, since: Date.parse(c.updated_at) || 0,
            project: String(c.project?.name || ""), starred: !!c.is_starred,
            link: `claude://claude.ai/chat/${c.uuid}`, web: `${CLAUDE}/chat/${c.uuid}`, kind: "chat",
          });
        }
      }
      return { ok: true, connected: true, chats: out };
    } catch (e) {
      if (!(e instanceof SignIn)) console.error("reading the claude.ai chats failed", e);
      return { ok: false, connected: false, signin: e instanceof SignIn, error: e instanceof SignIn ? "" : "Chats didn’t answer." };
    }
  });

  // The last thing he asked in one chat and the last thing said back, for the page's detail.
  // Only a message's text blocks are words: claude.ai's flattened text stands a fenced "This block
  // is not supported on your current device yet." in for every tool call, artifact or widget, and
  // a reply made of those read as a wall of that line.
  const NOT_SHOWN = /`{3}\s*This block is not supported on your current device yet\.?\s*`{3}/gi;
  const blocksOf = (m) => Array.isArray(m?.content) && m.content.length
    ? m.content.filter((b) => b?.type === "text").map((b) => b?.text || "") : null;
  const textOf = (m) => {
    const blocks = blocksOf(m) || [m?.text || ""];
    return blocks.join(" ").replace(NOT_SHOWN, " ").replace(/\s+/g, " ").trim();
  };
  // The same with its paragraphs kept, for the whole conversation.
  const linesOf = (m) => (blocksOf(m)?.join("\n\n") ?? (m?.text || "")).replace(NOT_SHOWN, " ").replace(/[ \t]+/g, " ").replace(/\n{3,}/g, "\n\n").trim();
  ipcMain.handle("mb:webchat", async (_e, org, uuid) => {
    if (!orgsSeen?.includes(org) || !/^[0-9a-f-]{36}$/i.test(String(uuid))) return { ok: false };
    try {
      const c = await claudeJSON(`/api/organizations/${org}/chat_conversations/${uuid}?tree=False&rendering_mode=messages`);
      const msgs = Array.isArray(c?.chat_messages) ? c.chat_messages : [];
      const last = (who) => textOf([...msgs].reverse().find((m) => m?.sender === who && textOf(m)));
      const log = msgs.map((m) => ({ who: m?.sender === "human" ? "you" : "them", text: linesOf(m).slice(0, 8000) })).filter((m) => m.text).slice(-300);
      return { ok: true, asked: last("human").slice(0, 280), said: last("assistant").slice(0, 600), turns: msgs.filter((m) => m?.sender === "human").length, log };
    } catch (e) {
      if (!(e instanceof SignIn)) console.error("reading a claude.ai chat failed", e);
      return { ok: false };
    }
  });

  // The routines in Claude: the Claude app's scheduled tasks, which belong to the account rather
  // than a machine. Read with the same sign-in and handed to the Core (RoutineService.py keep), which
  // says each schedule in words and keeps the list for the phone; the page then reads the whole
  // list from the Core like everything else. claude.ai's routines list first, and its older list
  // of scheduled tasks where that one is not there.
  const pick = (o, ...keys) => { for (const k of keys) if (o?.[k] != null && o[k] !== "") return o[k]; return undefined; };
  async function claudeRoutinesOf(org) {
    try {
      const r = await jar().fetch(`${CLAUDE}/v1/code/triggers?limit=100`, {
        headers: { accept: "application/json", "anthropic-version": "2023-06-01", "anthropic-beta": "ccr-triggers-2026-01-30", "x-organization-uuid": org },
        signal: AbortSignal.timeout(20000),
      });
      if (r.status === 401) throw new SignIn("signin");
      if (r.ok) {
        const got = await r.json();
        if (Array.isArray(got?.data)) return got.data;
      }
    } catch (e) {
      if (e instanceof SignIn) throw e;
      console.warn("reading the list of triggers failed", e);
    }
    const got = await claudeJSON(`/api/organizations/${org}/cowork/scheduled_tasks`);
    return Array.isArray(got) ? got : got?.data || got?.scheduled_tasks || got?.tasks || [];
  }
  function passOn(rows) {
    return new Promise((resolve) => {
      if (!host.ssh) { resolve(false); return; }
      // The fallback covers a Pi still on the flat layout, before its server is released.
      const p = askCore('f=~/voice-assistant/services/routines/RoutineService.py; [ -f "$f" ] || f=~/voice-assistant/routines.py; python3 "$f" keep', 30000, (err, _out, stderr) => {
        if (err) console.error("passing the routines to the Core failed", err, stderr);
        resolve(!err);
      });
      // Where ssh ends before this is written, the callback above has the reason.
      p.stdin.on("error", () => {});
      p.stdin.end(JSON.stringify({ routines: rows }));
    });
  }
  let routinesRead = 0;
  ipcMain.handle("mb:claude-routines", async (_e, force) => {
    if (!force && Date.now() - routinesRead < 5 * 60000) return { ok: true, fresh: false };
    try {
      const rows = [];
      for (const o of (await chatOrgs()).slice(0, 4)) {
        for (const t of await claudeRoutinesOf(o.uuid)) {
          const ds = t?.derived_state || {};
          const name = String(pick(t, "name", "title") || "").trim();
          if (!name) continue;
          rows.push({
            id: String(pick(t, "id", "uuid", "taskId") || ""), name,
            enabled: pick(t, "enabled") !== false && !t?.paused,
            cron: String(pick(t, "cron_expression", "cronExpression", "cron") || ""),
            next: pick(t, "next_run_at", "nextRunAt", "fire_at", "fireAt") || null,
            last: pick(t, "last_run_at", "lastRunAt") || null,
            prompt: String(pick(ds, "prompt") || pick(t, "prompt", "description") || "").slice(0, 900),
            model: String(pick(ds, "model") || pick(t, "model") || ""),
            kind: String(pick(t, "created_kind") || "task"),
          });
        }
      }
      const passed = await passOn(rows);
      if (passed) routinesRead = Date.now();
      return { ok: passed, connected: true, count: rows.length };
    } catch (e) {
      if (!(e instanceof SignIn)) console.error("reading the routines in Claude failed", e);
      return { ok: false, connected: false, signin: e instanceof SignIn };
    }
  });

  // The sign-in: claude.ai's own page in a window of Sunday's, closed by itself once signed in.
  let signInWin = null;
  ipcMain.handle("mb:webchats-signin", () => new Promise((resolve) => {
    if (signInWin) { signInWin.show(); signInWin.focus(); resolve(false); return; }
    jar();
    signInWin = new BrowserWindow({
      width: 480, height: 760, title: "Sign in", autoHideMenuBar: true,
      webPreferences: { partition: PART, contextIsolation: true, sandbox: true, nodeIntegration: false },
    });
    const check = async () => {
      try { await chatOrgs(); if (signInWin && !signInWin.isDestroyed()) signInWin.close(); } catch (_) {}
    };
    const went = (_e, url) => { if (!/\/(login|magic-link|auth)/.test(url)) check(); };
    signInWin.webContents.on("did-navigate", went);
    signInWin.webContents.on("did-navigate-in-page", went);
    signInWin.webContents.setWindowOpenHandler(({ url }) => {
      if (/^https:\/\//.test(url)) shell.openExternal(url).catch((e) => console.warn("opening a sign-in link failed", e));
      return { action: "deny" };
    });
    signInWin.on("closed", async () => {
      signInWin = null;
      let ok = false;
      try { await chatOrgs(); ok = true; } catch (e) { if (!(e instanceof SignIn)) console.warn("checking the claude.ai sign-in failed", e); }
      resolve(ok);
    });
    signInWin.loadURL(`${CLAUDE}/login`).catch((e) => console.warn("loading the claude.ai sign-in failed", e));
    app.focus({ steal: true });
  }));

  // Opening a conversation: in the Claude app, where it lives.
  ipcMain.on("mb:open-link", (_e, url) => {
    url = String(url || "");
    if (/^claude:\/\/claude\.ai\/(epitaxy\/local_|chat\/)[0-9a-zA-Z_-]+$/.test(url) || /^https:\/\/claude\.ai\/chat\/[0-9a-f-]{36}$/.test(url)) {
      shell.openExternal(url).catch((e) => console.warn("opening a conversation's link failed", e));
    }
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
      platform: process.platform,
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

  ipcMain.handle("mb:listen", () => ctx.earListen?.() || false);
  ipcMain.on("mb:wide", (_e, on) => setWide(!!on));
  ipcMain.on("mb:hide", () => hide());
  ipcMain.on("mb:quit", () => app.quit());
  ipcMain.on("mb:overlay", (_e, on) => (on ? open("home", false) : hide()));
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
    if (cap.isVisible()) cap.setBounds(byMark(CAPTION_W, capH));
  });
  ipcMain.on("mb:caption-click", () => open(null, false));
  // He clicked or typed in the popup: it is his now, and stays when the details go.
  ipcMain.on("mb:touched", () => { autoDetails = false; });

  // ------------------------------------------------------------------ the app's menu

  // On the Mac, Sunday's own menu (for Quit and Command-W) and editing, for the keys in its
  // fields. The tabs have their keys in the page. Windows has no app menu.
  Menu.setApplicationMenu(isMac ? Menu.buildFromTemplate([
    { label: "Sunday", submenu: [
      { role: "about", label: "About Sunday" },
      { type: "separator" },
      { label: "Settings…", accelerator: "Command+,", click: () => open("settings", false) },
      { label: "Close", accelerator: "Command+W", click: () => hide() },
      { type: "separator" },
      { role: "quit", label: "Quit Sunday" },
    ] },
    { role: "editMenu" },
  ]) : null);

  // ------------------------------------------------------------------ start

  tray = new Tray(ctx.sunImage("offline", 0));
  tray.setIgnoreDoubleClickEvents(true);
  tray.on("click", toggle);
  // On the Mac the right click opens it too; on Windows it is the usual short menu.
  if (isWindows) {
    tray.on("right-click", () => tray.popUpContextMenu(Menu.buildFromTemplate([
      { label: "Open Sunday", click: () => open("home", false) },
      { label: "Settings", click: () => open("settings", false) },
      { type: "separator" },
      { label: "Quit Sunday", click: () => app.quit() },
    ])));
  } else tray.on("right-click", toggle);
  createWindow();
  createCaption();
  setTray("idle");
  for (const ev of ["display-added", "display-removed", "display-metrics-changed"]) {
    screen.on(ev, () => {
      if (win.isVisible()) win.setBounds(popBounds());
      placeCaption();
    });
  }

  return {
    send,
    // The connection came or went: the mark shows it.
    update: () => setTray(trayKind),
    // Another copy was opened: the popup opens, on --tab=<name> if one is given.
    opened(argv) {
      const a = argv.find((x) => x.startsWith("--tab=") || x.startsWith("--app="));
      open(a ? a.split("=")[1] : null, false);
    },
  };
};
