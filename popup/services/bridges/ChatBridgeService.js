const { contextBridge, ipcRenderer } = require("electron");

// Sunday's chat window (ChatView.html), on the Mac and Windows.
const on = (channel) => (fn) => ipcRenderer.on(channel, (_e, ...args) => fn(...args));
contextBridge.exposeInMainWorld("chat", {
  platform: process.platform,
  place: process.platform === "darwin" ? "mac" : "pc",
  send: (id, text, chatId, isPrivate) => ipcRenderer.send("chat:send", id, text, chatId, isPrivate),
  stop: (id) => ipcRenderer.send("chat:stop", id),
  close: () => ipcRenderer.send("chat:close"),
  reveal: (chatId, file) => ipcRenderer.send("chat:reveal", chatId, file),
  // the chats
  open: (id) => ipcRenderer.send("chat:open", id),
  onOpened: on("chat:opened"),
  remove: (id) => ipcRenderer.invoke("chat:delete", id),
  onList: on("chat:list"),
  // a reply as it comes
  onStarted: on("chat:started"),
  onToken: on("chat:token"),
  onStep: on("chat:step"),
  onFile: on("chat:file"),
  onDone: on("chat:done"),
  onError: on("chat:error"),
  onStatus: on("chat:status"),
});
