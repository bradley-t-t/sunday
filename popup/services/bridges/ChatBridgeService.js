const { contextBridge, ipcRenderer } = require("electron");

// Sunday's chat window (ChatView.html), on the Mac and Windows.
const on = (channel) => (fn) => ipcRenderer.on(channel, (_e, ...args) => fn(...args));
contextBridge.exposeInMainWorld("chat", {
  platform: process.platform,
  send: (id, text, isPrivate) => ipcRenderer.send("chat:send", id, text, isPrivate),
  stop: () => ipcRenderer.send("chat:stop"),
  reset: () => ipcRenderer.send("chat:reset"),
  close: () => ipcRenderer.send("chat:close"),
  reveal: (file) => ipcRenderer.send("chat:reveal", file),
  // the saved chats
  chats: () => ipcRenderer.invoke("chat:chats"),
  open: (id) => ipcRenderer.invoke("chat:open", id),
  remove: (id) => ipcRenderer.invoke("chat:delete", id),
  onList: on("chat:list"),
  // a reply as it comes
  onToken: on("chat:token"),
  onStep: on("chat:step"),
  onFile: on("chat:file"),
  onDone: on("chat:done"),
  onError: on("chat:error"),
  onStatus: on("chat:status"),
});
