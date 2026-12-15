// The Devices window on the Mac and Windows: every TV and computer in the house, each with a remote for
// its kind. The devices are the Core's (devices/ on the Pi), reached through the gateway's /devices calls
// over the chat window's own tunnel (ChatLinkService.js).

const path = require("path");
const { app, BrowserWindow, ipcMain, nativeTheme } = require("electron");

const isMac = process.platform === "darwin";

// link: the chat window's way to the Core. others: the app's other windows, any of which keeps the Dock icon.
module.exports = function startLocalDevices({ link, others = () => [] }) {
  let win = null;
  const window = () => (win && !win.isDestroyed() ? win : null);
  const ground = () => (nativeTheme.shouldUseDarkColors ? "#000000" : "#ffffff");

  // The answer to a call, or one that says the Core couldn't be reached.
  const ask = (where, body) => link.ask(where, body).catch((e) => {
    console.warn(`the devices call ${where} failed`, e.message);
    return { ok: false, unreachable: !e.status, say: e.status ? "Sunday couldn't do that just now." : "The Core is out of reach." };
  });

  function open() {
    if (window()) {
      if (win.isMinimized()) win.restore();
      win.show();
      win.focus();
      return;
    }
    win = new BrowserWindow({
      width: 980,
      height: 720,
      minWidth: 640,
      minHeight: 560,
      show: false,
      title: "Devices",
      backgroundColor: ground(),
      ...(isMac ? { titleBarStyle: "hiddenInset", trafficLightPosition: { x: 18, y: 18 } } : { autoHideMenuBar: true }),
      webPreferences: { preload: path.join(__dirname, "..", "bridges", "DeviceBridgeService.js"), spellcheck: false },
    });
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.once("ready-to-show", () => { win.show(); win.focus(); });
    win.on("closed", () => { win = null; if (isMac && !others().some((w) => w && !w.isDestroyed())) app.dock?.hide(); });
    win.loadFile(path.join(__dirname, "..", "..", "views", "devices", "DeviceView.html")).catch((e) => console.error("loading the devices failed", e));
    if (isMac) app.dock?.show().catch(() => {});
  }

  ipcMain.handle("devices:list", () => ask("/devices?status=0"));
  ipcMain.handle("devices:call", (_e, tool, args) => ask("/devices/do", { tool, arguments: args || {} }));
  ipcMain.on("devices:close", () => win?.close());
  nativeTheme.on("updated", () => win?.setBackgroundColor(ground()));

  return { open, window };
};
