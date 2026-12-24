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

  // Volume calls go to a device one at a time, in order. They wait here, so closing the window loses none.
  const volumes = new Map();       // device -> the calls waiting, while one is on its way
  const isStep = ({ action }) => action === "up" || action === "down";
  const signed = ({ action, amount }) => (action === "up" ? amount : -amount);

  // A set replaces the levels and steps still waiting, and steps in a row become one. Nothing else is dropped.
  // The answer goes to the last call, and null to those it replaced.
  function volume(args) {
    return new Promise((tell) => {
      const isFree = !volumes.has(args.device);
      let waiting = volumes.get(args.device) || [];
      const replaced = args.action === "set" ? waiting.filter((w) => isStep(w.args) || w.args.action === "set")
        : isStep(args) && waiting.length && isStep(waiting.at(-1).args) ? [waiting.at(-1)] : [];
      waiting = waiting.filter((w) => !replaced.includes(w));
      const tells = [...replaced.flatMap((w) => w.tells), tell];
      if (isStep(args) && replaced.length) {
        const by = signed(replaced[0].args) + signed(args);
        args = { ...args, action: by > 0 ? "up" : "down", amount: Math.min(100, Math.abs(by)) };
      }
      if (isStep(args) && args.amount === 0) tells.forEach((t) => t(null));
      else waiting.push({ args, tells });
      volumes.set(args.device, waiting);
      if (isFree) send(args.device);
    });
  }

  async function send(device) {
    for (let next; (next = volumes.get(device).shift());) {
      const out = await ask("/devices/do", { tool: "set_volume", arguments: next.args });
      next.tells.forEach((t, i) => t(i === next.tells.length - 1 ? out : null));
    }
    volumes.delete(device);
  }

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
      minWidth: 380,
      minHeight: 540,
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
  ipcMain.handle("devices:call", (_e, tool, args) => (tool === "set_volume" ? volume(args) : ask("/devices/do", { tool, arguments: args || {} })));
  ipcMain.on("devices:close", () => win?.close());
  nativeTheme.on("updated", () => win?.setBackgroundColor(ground()));

  return { open, window };
};
