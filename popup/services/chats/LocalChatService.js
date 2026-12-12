// The chat window on the Mac and Windows: the saved chats, the open one and Private Mode, over the
// engine that writes the replies (ChatEngineService.js) on the computer the window is on.

const path = require("path");
const { app, BrowserWindow, ipcMain, nativeTheme, shell } = require("electron");
const chatEngine = require("./ChatEngineService.js");

const TUNNEL_PORT = 18795;         // the Mac's end of the tunnel, so one left by a crash is used again
const isMac = process.platform === "darwin";

module.exports = function startLocalChat() {
  let win = null;
  let current = null;              // the reply being written: { id, stop, done }
  let talk = null;                 // the saved chat that is open, once it has a message
  let secret = null;               // a private chat: { dir, lines }, its lines only in memory

  function send(channel, ...data) {
    if (win && !win.isDestroyed()) win.webContents.send(channel, ...data);
  }
  const status = (s) => send("chat:status", s);
  const engine = chatEngine({ dataDir: app.getPath("userData"), tunnelPort: TUNNEL_PORT, onStatus: status });
  const { store } = engine;

  // Ends the chat that is open: the reply being written and, for a private one, everything in it.
  function reset() {
    const was = current, dir = secret?.dir;
    current = null;
    talk = null;
    secret = null;
    was?.stop();
    if (dir) (was ? was.done : Promise.resolve()).then(() => engine.remove(dir));
  }

  function reply(id, text, isPrivate) {
    current?.stop();
    if (isPrivate) secret ||= { dir: engine.privateFolder(), lines: [] };
    else talk ||= store.create(text);
    const job = engine.reply({
      chat: isPrivate ? secret : talk,
      text,
      home: isPrivate ? secret.dir : "",
      on: {
        token: (t) => send("chat:token", id, t),
        step: (label) => send("chat:step", id, label),
        file: (file) => send("chat:file", id, file),
        saved: (chat) => send("chat:list", store.list(), chat.id),
      },
    });
    const mine = { id, ...job };
    current = mine;
    job.done.then((trouble) => {
      if (current === mine) current = null;
      if (trouble) send("chat:error", id, trouble);
      else send("chat:done", id);
    });
  }

  const ground = () => (nativeTheme.shouldUseDarkColors ? "#000000" : "#ffffff");

  function open() {
    if (win && !win.isDestroyed()) {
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
    win.on("closed", () => { reset(); win = null; if (isMac) app.dock?.hide(); });
    win.loadFile(path.join(__dirname, "..", "..", "views", "chats", "ChatView.html")).catch((e) => console.error("loading the chat failed", e));
    if (isMac) app.dock?.show().catch(() => {});
    engine.wake().then((ok) => status(ok ? "ready" : "unreachable"));
  }

  ipcMain.on("chat:send", (_e, id, text, isPrivate) => reply(id, text, isPrivate));
  ipcMain.on("chat:stop", () => current?.stop());
  ipcMain.on("chat:reset", reset);
  ipcMain.handle("chat:chats", () => store.list());
  ipcMain.handle("chat:open", (_e, id) => {
    if (talk?.id === id) return talk;
    reset();
    talk = store.read(id);
    return talk;
  });
  ipcMain.handle("chat:delete", (_e, id) => {
    const open = talk?.id === id ? talk : null;
    if (open) { open.deleted = true; reset(); }
    store.remove(id);
    return store.list();
  });
  // Shows a file in its folder, and only one this chat wrote.
  ipcMain.on("chat:reveal", (_e, file) => {
    if ((secret || talk)?.lines.some((l) => l.files?.includes(file))) shell.showItemInFolder(path.normalize(file));
  });
  ipcMain.on("chat:close", () => win?.close());
  nativeTheme.on("updated", () => win?.setBackgroundColor(ground()));
  app.on("before-quit", () => {
    engine.close();
    current?.stop();
    if (secret) engine.removeNow(secret.dir);
  });
  engine.sweep();

  return { open };
};
