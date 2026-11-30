const { contextBridge, ipcRenderer } = require("electron");

// Sunday's menu bar window and its live caption (app.html, live.html), on the Mac.
const on = (channel) => (fn) => ipcRenderer.on(channel, (_e, ...args) => fn(...args));
contextBridge.exposeInMainWorld("sunday", {
  servers: () => ipcRenderer.invoke("servers"),
  machine: () => ipcRenderer.invoke("machine"),
  connection: (ok) => ipcRenderer.send("connection", ok),
  voice: (on) => ipcRenderer.send("voice", on),
  light: (on) => ipcRenderer.send("light", on),
  onComputerAudio: on("computer-audio"),
  onToggleVoice: on("toggle-voice"),
  overlay: (on) => ipcRenderer.send("mb:overlay", on),
  // the window
  size: (h) => ipcRenderer.send("mb:size", h),
  expand: (tab) => ipcRenderer.send("mb:expand", tab),
  collapse: () => ipcRenderer.send("mb:collapse"),
  hide: () => ipcRenderer.send("mb:hide"),
  quit: () => ipcRenderer.send("mb:quit"),
  touched: () => ipcRenderer.send("mb:touched"),
  onMode: on("mb:mode"),
  onLeaving: on("mb:leaving"),
  onShown: on("mb:shown"),
  onOpenTab: on("mb:tab"),
  tray: (kind) => ipcRenderer.send("mb:tray", kind),
  live: (caption) => ipcRenderer.send("mb:live", caption),
  // the Pi and the settings
  pi: (kind, args) => ipcRenderer.invoke("mb:pi", kind, args),
  settings: () => ipcRenderer.invoke("mb:settings"),
  set: (key, value) => ipcRenderer.invoke("mb:set", key, value),
  // the details of an answer
  canvas: (payload) => ipcRenderer.send("mb:canvas", payload),
  canvasClose: (id, by) => ipcRenderer.send("mb:canvas-close", id, by),
  canvasSpeaking: (state) => ipcRenderer.send("mb:canvas-speaking", state),
  detailsRect: (rect) => ipcRenderer.send("mb:details-rect", rect),
  detailsClose: () => ipcRenderer.send("mb:details-close"),
  onCanvasOpen: on("mb:canvas-open"),
  onCanvasReport: on("mb:canvas-report"),
  onCanvasClosedHere: on("mb:canvas-closed-here"),
  // the live caption
  onCaption: on("mb:caption"),
  captionHeight: (h) => ipcRenderer.send("mb:caption-height", h),
  captionClick: () => ipcRenderer.send("mb:caption-click"),
});
