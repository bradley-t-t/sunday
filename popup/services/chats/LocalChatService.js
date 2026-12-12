// The chat window on the Mac and Windows: the chats, the open one and Private Mode, over the engine
// that writes the replies (ChatEngineService.js) on the computer the window is on. A reply goes on
// whatever the window shows, and whether it is open at all, until it is done, stopped or its chat is
// deleted.

const path = require("path");
const { app, BrowserWindow, ipcMain, nativeTheme, shell } = require("electron");
const chatEngine = require("./ChatEngineService.js");

const TUNNEL_PORT = 18795;         // the Mac's end of the tunnel, so one left by a crash is used again
const isMac = process.platform === "darwin";

module.exports = function startLocalChat() {
  let win = null;
  const writing = new Map();       // the replies being written, by their chat's id: { id, chat, stop, done, save }

  function send(channel, ...data) {
    if (win && !win.isDestroyed()) win.webContents.send(channel, ...data);
  }
  const status = (s) => send("chat:status", s);
  const engine = chatEngine({ dataDir: app.getPath("userData"), tunnelPort: TUNNEL_PORT, onStatus: status });
  const { store } = engine;

  const chats = () => store.list().map((c) => ({ ...c, writing: writing.has(c.id) }));
  const chatOf = (id) => writing.get(id)?.chat || store.read(id);

  // Answers a message in chat `chatId`, or in a new one when there is no such chat.
  function reply(id, text, chatId, isPrivate) {
    if (writing.has(chatId)) return;
    const chat = store.read(chatId) || store.create(text, isPrivate);
    send("chat:started", id, chat.id);
    const job = engine.reply({
      chat,
      text,
      on: {
        token: (t) => send("chat:token", id, t),
        step: (label) => send("chat:step", id, label),
        file: (file) => send("chat:file", id, file),
      },
    });
    writing.set(chat.id, { id, chat, ...job });
    send("chat:list", chats());
    job.done.then((trouble) => {
      writing.delete(chat.id);
      if (!chat.deleted) send("chat:list", chats());
      if (trouble) send("chat:error", id, trouble);
      else send("chat:done", id);
    });
  }

  async function remove(id) {
    const job = writing.get(id);
    if (job) {
      job.chat.deleted = true;
      job.stop();
      await job.done;
    }
    try { store.remove(id); } catch (e) { console.warn("deleting a chat failed", e.code); }
    return chats();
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
    win.on("closed", () => { win = null; if (isMac) app.dock?.hide(); });
    win.loadFile(path.join(__dirname, "..", "..", "views", "chats", "ChatView.html")).catch((e) => console.error("loading the chat failed", e));
    if (isMac) app.dock?.show().catch(() => {});
    engine.wake().then((ok) => status(ok ? "ready" : "unreachable"));
  }

  ipcMain.on("chat:send", (_e, id, text, chatId, isPrivate) => reply(id, text, chatId, isPrivate));
  ipcMain.on("chat:stop", (_e, id) => [...writing.values()].find((w) => w.id === id)?.stop());
  ipcMain.handle("chat:chats", chats);
  // Sent the way the reply's words are, so none of them falls between the chat and what follows it.
  ipcMain.on("chat:open", (_e, id) => {
    const chat = chatOf(id);
    if (chat) send("chat:opened", chat, writing.get(id)?.id || "");
  });
  ipcMain.handle("chat:delete", (_e, id) => remove(id));
  // Shows a file in its folder, and only one that chat wrote.
  ipcMain.on("chat:reveal", (_e, id, file) => {
    if (chatOf(id)?.lines.some((l) => l.files?.includes(file))) shell.showItemInFolder(path.normalize(file));
  });
  ipcMain.on("chat:close", () => win?.close());
  nativeTheme.on("updated", () => win?.setBackgroundColor(ground()));
  app.on("before-quit", () => {
    for (const job of writing.values()) { job.stop(); job.save(); }
    engine.close();
  });
  engine.sweep();

  return { open };
};
