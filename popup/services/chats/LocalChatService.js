// The chat window on the Mac and Windows. The chats are the Core's, the same on every device, and are
// fetched from it (ChatLinkService.js). A message is answered on this computer, in a process of its own
// (ChatHostService.js) that hands the Core each word, so a reply goes on whatever the window shows and
// whether the app is open at all. The window follows the open chat's reply from the Core, wherever it
// is being written.

const { fork } = require("child_process");
const fs = require("fs");
const path = require("path");
const { app, BrowserWindow, ipcMain, nativeTheme, powerMonitor, shell } = require("electron");
const chatEngine = require("./ChatEngineService.js");
const chatLink = require("./ChatLinkService.js");
const vaults = require("./ChatVaultService.js");
const { modelOf } = require("../../constants/chats/ChatModelConstants.js");

const TUNNEL_PORT = 18795;         // the Mac's end of the tunnel, so one left by a crash is used again
const LIST_MS = 5000;              // how often the list is fetched while the window is in front
const LOCK_MS = 300000;            // the private chats lock after this long with the window unused
const TRIES = 15;                  // in a row at a reply's stream before it counts as out of reach
const isMac = process.platform === "darwin";
const { PLACE } = chatEngine;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// others: the app's other windows, any of which keeps the Mac's Dock icon.
module.exports = function startLocalChat({ ssh, others = () => [] }) {
  let win = null;
  let followed = null;             // ends the following of the open chat's reply
  let sending = Promise.resolve(); // the message on its way to the Core
  let vault;                       // the private chats' lock (ChatVaultService.js), null when they have none yet
  let key = "";                    // what opens them, held only here and only while they are open
  let used = 0;                    // when the window was last used
  let picked = null;               // the model the window said it writes to, null until it has

  const window = () => (win && !win.isDestroyed() ? win : null);
  const send = (channel, ...data) => window()?.webContents.send(channel, ...data);
  const status = (s) => send("chat:status", s);
  const dataDir = app.getPath("userData");
  const engine = chatEngine({ dataDir, tunnelPort: TUNNEL_PORT, onStatus: (s) => { if (picked?.local) status(s); } });
  const { store } = engine;
  const link = chatLink(ssh);

  // Gets the model ready, and says how it is unless the window has picked another since.
  async function wake(id) {
    const mine = picked = modelOf(id);
    const ok = await engine.wake(mine.id);
    if (picked === mine) status(ok ? "ready" : "unreachable");
  }

  // A question about the chats, with the private ones' key while they are open.
  const ask = (where, body = {}) => link.ask(where, key ? { ...body, key } : body);
  const tellLock = () => send("chat:lock", vault === undefined ? "unknown" : key ? "open" : vault ? "locked" : "new");

  function listed({ chats, models, vault: now = null, open }) {
    vault = now;
    if (key && !open) return lock();       // not this vault's key any more
    tellLock();
    send("chat:list", key ? chats : chats.filter((c) => !c.private), models);
  }

  // Forgets the key. A private reply being written goes on, and is there when they are opened again.
  function lock() {
    if (!key) return;
    key = "";
    followed?.abort();
    window()?.setContentProtection(false);
    tellLock();
    refresh();
  }

  function unlocked(opened) {
    if (!window()) return;
    key = opened;
    used = Date.now();
    window()?.setContentProtection(true);      // no other program gets a picture of the window
    tellLock();
    return refresh();
  }

  // Opens the private chats, or gives them their lock when they have none. Says what went wrong, "" for nothing.
  async function unlock(passphrase) {
    try {
      if (vault) {
        const opened = await vaults.unlock(vault, passphrase);
        if (!opened) return "wrong";
        await unlocked(opened);
        return "";
      }
      if (vault === undefined || passphrase.trim().length < vaults.PASSPHRASE_MIN) return "failed";
      const made = await vaults.make(passphrase);
      if (!(await link.ask("/chat/vault", made)).ok) { await refresh(); return "failed"; }   // made on another device meanwhile
      vault = made.vault;
      await unlocked(made.key);
      return "";
    } catch (e) { console.warn("opening the private chats failed", e.code || e.name); return "failed"; }
  }

  async function refresh() {
    const asked = Date.now(), own = key;
    try {
      const list = await ask("/chat/list");
      if (own !== key) return;             // opened or locked meanwhile, which asks again
      store.prune(list.chats.map((c) => c.id), asked);
      listed(list);
      if (await handOver()) return refresh();
    } catch (e) { console.warn("fetching the chats failed", e.message); status("unreachable"); }
  }

  // Shows a chat as the Core has it, after a reply whose words changed on the way.
  async function reread(id, signal) {
    try {
      const { chat } = await ask("/chat/open", { id });
      if (chat && !signal.aborted) send("chat:opened", chat, "");
    } catch (e) { console.warn("reading a chat again failed", e.message); }
  }

  // Follows a reply on the Core from its start. A stream that breaks is picked up where it left off.
  async function follow(id, chatId) {
    followed?.abort();
    const { signal } = followed = new AbortController();
    let seen = 0, isRewritten = false;
    for (let misses = 0; misses < TRIES && !signal.aborted; misses++) {
      try {
        for await (const [number, event] of link.events(id, seen, signal)) {
          if (signal.aborted) return;
          seen = number;
          misses = 0;
          if (event.type === "status") status(event.status);
          else if (event.type === "done" || event.type === "error") {
            send(`chat:${event.type}`, id, event.why);
            if (isRewritten) await reread(chatId, signal);
            return refresh();
          } else if (event.type === "answer") isRewritten = true;
          else send(`chat:${event.type}`, id, event.text);
        }
      } catch (e) {
        if (signal.aborted) return;
        if (e.status === 404) return openChat(chatId);     // over and let go: the chat has it
      }
      await sleep(Math.min(misses + 1, 4) * 1000);
    }
    if (!signal.aborted) send("chat:error", id, "unreachable");
  }

  // Opens a chat, "" for a new one, and follows the reply being written in it.
  async function openChat(id) {
    followed?.abort();
    if (!id) return;
    const { signal } = followed = new AbortController();
    try {
      const { chat, reply: writing } = await ask("/chat/open", { id });
      if (signal.aborted) return;
      if (!chat) return refresh();
      // The reply is followed from its start, so its line starts empty.
      if (writing) Object.assign(chat.lines.at(-1), { text: "", steps: [], files: [] });
      send("chat:opened", chat, writing);
      if (writing) follow(writing, id);
    } catch (e) { console.warn("opening a chat failed", e.message); }
  }

  // Answers a message in chat `chatId`, or in a new one when there is no such chat.
  async function reply(id, text, chatId, isPrivate, model) {
    followed?.abort();
    const { signal } = followed = new AbortController();
    let chat;
    const own = isPrivate ? { key } : {};
    try { ({ chat } = await link.ask("/chat/begin", { ...own, reply: id, id: chatId, text, model, private: isPrivate, place: PLACE })); } catch (e) {
      console.warn("sending a message failed", e.message);
      return send("chat:error", id, "unsent");
    }
    send("chat:started", id, chat.id);
    const host = fork(path.join(__dirname, "ChatHostService.js"), [dataDir], { detached: true, stdio: ["ignore", "ignore", "ignore", "ipc"], windowsHide: true });
    host.on("error", (e) => console.warn("starting a reply failed", e.message));
    host.send({ ssh, reply: id, chat, text, model, ...own }, () => { host.disconnect(); host.unref(); });
    refresh();
    if (!signal.aborted) follow(id, chat.id);       // another chat may be open by now
  }

  async function remove(id) {
    const own = key;
    try {
      const list = await ask("/chat/delete", { id });
      store.removeWork(id);
      if (own === key) listed(list);
      return true;
    } catch (e) { console.warn("deleting a chat failed", e.message); return false; }
  }

  // The chats this computer kept for itself, handed to the Core and then gone from here. True when
  // any were.
  let handing = false;
  async function handOver() {
    const own = handing ? [] : store.list();
    if (!own.length) return false;
    handing = true;
    try { for (const { id } of own) await handOne(id); } finally { handing = false; }
    fs.rmSync(path.join(dataDir, "agent", "projects"), { recursive: true, force: true });
    return true;
  }
  async function handOne(id) {
    const chat = store.read(id);
    for (const line of chat.lines) if (line.who === "sunday") line.place ||= PLACE;
    if (!(await link.ask("/chat/import", { chat })).ok) throw new Error("the Core didn't keep a chat handed to it");
    store.remove(id);
  }

  const ground = () => (nativeTheme.shouldUseDarkColors ? "#000000" : "#ffffff");

  function open() {
    if (window()) {
      if (win.isMinimized()) win.restore();
      win.show();
      win.focus();
      return;
    }
    win = new BrowserWindow({
      width: 1280,
      height: 820,
      minWidth: 480,
      minHeight: 480,
      show: false,
      title: "Sunday",
      backgroundColor: ground(),
      ...(isMac ? { titleBarStyle: "hiddenInset", trafficLightPosition: { x: 18, y: 18 } } : { autoHideMenuBar: true }),
      webPreferences: { preload: path.join(__dirname, "..", "bridges", "ChatBridgeService.js"), spellcheck: true },
    });
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.once("ready-to-show", () => { win.maximize(); win.show(); win.focus(); });
    win.on("focus", refresh);
    win.on("closed", () => { lock(); followed?.abort(); win = null; picked = null; if (isMac && !others().some((w) => w && !w.isDestroyed())) app.dock?.hide(); });
    win.webContents.on("did-finish-load", () => { refresh(); if (!picked) wake(); });
    win.loadFile(path.join(__dirname, "..", "..", "views", "chats", "ChatView.html")).catch((e) => console.error("loading the chat failed", e));
    if (isMac) app.dock?.show().catch(() => {});
  }

  ipcMain.on("chat:send", (_e, ...message) => { sending = reply(...message); });
  ipcMain.on("chat:wake", (_e, model) => wake(model));
  ipcMain.on("chat:stop", async (_e, id) => {
    await sending;
    link.ask("/chat/stop", { reply: id }).catch((e) => console.warn("stopping a reply failed", e.message));
  });
  ipcMain.on("chat:open", (_e, id) => openChat(id));
  ipcMain.handle("chat:unlock", (_e, passphrase) => unlock(String(passphrase)));
  ipcMain.on("chat:lock", lock);
  ipcMain.handle("chat:delete", (_e, id) => remove(id));
  // Shows a file in its folder, and only one that chat wrote on this computer.
  ipcMain.on("chat:reveal", async (_e, id, file) => {
    const { chat } = await ask("/chat/open", { id }).catch(() => ({}));
    if (chat?.lines.some((l) => l.place === PLACE && l.files?.includes(file))) shell.showItemInFolder(path.normalize(file));
  });
  ipcMain.on("chat:close", () => win?.close());
  nativeTheme.on("updated", () => win?.setBackgroundColor(ground()));
  app.on("before-quit", () => { engine.close(); link.close(); });
  engine.sweep();
  setInterval(() => {
    if (win?.isFocused()) used = Math.max(used, Date.now() - powerMonitor.getSystemIdleTime() * 1000);
    if (Date.now() - used > LOCK_MS) lock();
    if (win?.isFocused()) refresh();
  }, LIST_MS);
  for (const event of ["lock-screen", "suspend"]) powerMonitor.on(event, lock);
  refresh();

  return { open, link, window };
};
