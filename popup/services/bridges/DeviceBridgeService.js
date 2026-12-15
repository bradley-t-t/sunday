const { contextBridge, ipcRenderer } = require("electron");

// Sunday's Devices window (DeviceView.html), on the Mac and Windows.
contextBridge.exposeInMainWorld("devices", {
  platform: process.platform,
  list: () => ipcRenderer.invoke("devices:list"),
  call: (tool, args) => ipcRenderer.invoke("devices:call", tool, args),
  close: () => ipcRenderer.send("devices:close"),
});
