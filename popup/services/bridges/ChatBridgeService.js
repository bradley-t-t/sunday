const { contextBridge, ipcRenderer } = require("electron");

// Sunday's chat window (ChatView.html), on the Mac and Windows.
const on = (channel) => (fn) => ipcRenderer.on(channel, (_e, ...args) => fn(...args));
contextBridge.exposeInMainWorld("chat", {
  send: (id, messages) => ipcRenderer.send("chat:send", id, messages),
  stop: () => ipcRenderer.send("chat:stop"),
  close: () => ipcRenderer.send("chat:close"),
  platform: process.platform,
  onToken: on("chat:token"),
  onDone: on("chat:done"),
  onError: on("chat:error"),
  onStatus: on("chat:status"),
});
