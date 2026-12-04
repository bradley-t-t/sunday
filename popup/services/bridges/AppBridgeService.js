const { contextBridge, ipcRenderer } = require("electron");

// Sunday's popup (PopupView.html), on the Mac and Windows.
const on = (channel) => (fn) => ipcRenderer.on(channel, (_e, ...args) => fn(...args));
contextBridge.exposeInMainWorld("sunday", {
  servers: () => ipcRenderer.invoke("servers"),
  machine: () => ipcRenderer.invoke("machine"),
  connection: (ok) => ipcRenderer.send("connection", ok),
  light: (on) => ipcRenderer.send("light", on),
  onComputerAudio: on("computer-audio"),
  overlay: (on) => ipcRenderer.send("mb:overlay", on),
  hide: () => ipcRenderer.send("mb:hide"),
  onShown: on("mb:shown"),
  // a listen started here, and stopping what Sunday is doing
  listen: () => ipcRenderer.invoke("mb:listen"),
  stop: () => ipcRenderer.send("mb:stop"),
  // the menu on the mark: what it shows as it is now, and what was picked in it
  menu: () => ipcRenderer.send("mb:menu"),
  menuState: (state) => ipcRenderer.send("mb:menu-state", state),
  onDo: on("mb:do"),
  // the live mark: a square of raw pixels, and what it is drawn on
  mark: (pixels, size) => ipcRenderer.send("mb:mark", pixels, size),
  onBar: on("mb:bar"),
});
