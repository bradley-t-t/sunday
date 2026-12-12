// The chat window: Sunday as a local model on the PC, written to instead of spoken to.
// The model is served by Magnitude on the PC (127.0.0.1:10100). Windows on the PC reaches it
// directly; the Mac reaches it through an SSH tunnel to the PC. When nothing answers, the service
// starts `magnitude serve` itself, so the chat never waits on anyone.

const { spawn, execFile } = require("child_process");
const fs = require("fs");
const net = require("net");
const path = require("path");
const { app, BrowserWindow, ipcMain, nativeTheme } = require("electron");

const MODEL_PORT = 10100;          // Magnitude on the PC
const TUNNEL_PORT = 18795;         // the Mac's end of the tunnel
const PC_SSH = "trentons-desktop";
const isMac = process.platform === "darwin";
const isWindows = process.platform === "win32";
const PROMPT = fs.readFileSync(path.join(__dirname, "..", "..", "constants", "prompts", "LocalChatPrompt.md"), "utf8").trim();
const MAGNITUDE = isWindows ? path.join(process.env.LOCALAPPDATA || "", "Programs", "Magnitude CLI", "magnitude.exe") : "";

module.exports = function startLocalChat() {
  const base = `http://127.0.0.1:${isMac ? TUNNEL_PORT : MODEL_PORT}/inference/v1`;
  let win = null;
  let tunnel = null;
  let model = "";
  let current = null;              // the reply being written: { id, controller }
  let waking = null;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function reachable() {
    try {
      const r = await fetch(`${base}/models`, { headers: { Authorization: "Bearer local" }, signal: AbortSignal.timeout(3000) });
      if (!r.ok) return false;
      const ids = ((await r.json()).data || []).map((m) => m.id);
      model = ids.find((id) => /abliterated|uncensored/i.test(id)) || ids[0] || "";
      return !!model;
    } catch (_) { return false; }
  }

  function portOpen(port) {
    return new Promise((resolve) => {
      const s = net.connect(port, "127.0.0.1");
      s.setTimeout(2000);
      s.once("connect", () => { s.destroy(); resolve(true); });
      s.once("error", () => resolve(false));
      s.once("timeout", () => { s.destroy(); resolve(false); });
    });
  }

  function openTunnel() {
    if (!isMac || tunnel || app.isQuitting) return;
    const proc = spawn("/usr/bin/ssh", [
      "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=15",
      "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2",
      "-L", `127.0.0.1:${TUNNEL_PORT}:127.0.0.1:${MODEL_PORT}`, PC_SSH,
    ], { stdio: "ignore" });
    tunnel = proc;
    const gone = () => { if (tunnel === proc) tunnel = null; };
    proc.on("exit", gone);
    proc.on("error", (e) => { console.warn("the chat tunnel failed", e.message); gone(); });
  }

  // Magnitude on the PC, started where it lives: as a detached process on Windows, and over SSH
  // through WMI from the Mac, so it outlives the connection that started it.
  function startServe() {
    if (isWindows) {
      if (!fs.existsSync(MAGNITUDE)) return;
      spawn(MAGNITUDE, ["serve"], { detached: true, stdio: "ignore", windowsHide: true }).unref();
      return;
    }
    const ps = [
      '$exe="$env:LOCALAPPDATA\\Programs\\Magnitude CLI\\magnitude.exe"',
      '$logs="$env:USERPROFILE\\.magnitude\\logs"',
      "New-Item -ItemType Directory -Force $logs | Out-Null",
      '$cmd="cmd.exe /c `"`"$exe`" serve > `"$logs\\serve.log`" 2>&1`""',
      "Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$cmd; CurrentDirectory=$env:USERPROFILE} | Out-Null",
    ].join("; ");
    const enc = Buffer.from(ps, "utf16le").toString("base64");
    execFile("/usr/bin/ssh", ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15", PC_SSH, `powershell -NoProfile -EncodedCommand ${enc}`],
      { timeout: 60000 }, (e) => { if (e) console.warn("starting the model failed", e.message); });
  }

  // Ready when the model answers; otherwise opens the way to it, starts it, and waits for it.
  function wake() {
    if (waking) return waking;
    waking = (async () => {
      if (await reachable()) return true;
      if (isMac) {
        openTunnel();
        for (let i = 0; i < 20 && !(await portOpen(TUNNEL_PORT)); i++) await sleep(1000);
        if (await reachable()) return true;
      }
      status("waking");
      startServe();
      for (let i = 0; i < 90; i++) {
        await sleep(1000);
        if (isMac && !tunnel) openTunnel();
        if (await reachable()) return true;
      }
      return false;
    })().finally(() => { waking = null; });
    return waking;
  }

  function send(channel, ...data) {
    if (win && !win.isDestroyed()) win.webContents.send(channel, ...data);
  }
  const status = (s) => send("chat:status", s);

  async function reply(id, messages) {
    current?.controller.abort();
    const controller = new AbortController();
    current = { id, controller };
    try {
      if (!(await wake())) { send("chat:error", id, "unreachable"); return; }
      status("ready");
      const r = await fetch(`${base}/chat/completions`, {
        method: "POST",
        signal: controller.signal,
        headers: { "Content-Type": "application/json", Authorization: "Bearer local" },
        body: JSON.stringify({
          model,
          stream: true,
          chat_template_kwargs: { enable_thinking: false },
          messages: [{ role: "system", content: PROMPT }, ...messages],
        }),
      });
      if (!r.ok) { console.warn("the model refused", r.status, await r.text()); send("chat:error", id, "failed"); return; }
      const decoder = new TextDecoder();
      let buf = "";
      for await (const chunk of r.body) {
        buf += decoder.decode(chunk, { stream: true });
        let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, i).trim();
          buf = buf.slice(i + 1);
          if (!line.startsWith("data:")) continue;
          const data = line.slice(5).trim();
          if (data === "[DONE]") continue;
          let delta;
          try { delta = JSON.parse(data).choices?.[0]?.delta || {}; } catch (_) { continue; }
          if (delta.content) send("chat:token", id, delta.content);
        }
      }
      send("chat:done", id);
    } catch (e) {
      if (controller.signal.aborted) send("chat:done", id);
      else { console.warn("the reply failed", e.message); send("chat:error", id, (await reachable()) ? "failed" : "unreachable"); }
    } finally {
      if (current?.controller === controller) current = null;
    }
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
      width: 560,
      height: 720,
      minWidth: 380,
      minHeight: 420,
      show: false,
      title: "Sunday",
      backgroundColor: ground(),
      ...(isMac ? { titleBarStyle: "hiddenInset", trafficLightPosition: { x: 16, y: 18 } } : { autoHideMenuBar: true }),
      webPreferences: { preload: path.join(__dirname, "..", "bridges", "ChatBridgeService.js"), spellcheck: true },
    });
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.once("ready-to-show", () => { win.show(); win.focus(); });
    win.on("closed", () => { current?.controller.abort(); win = null; if (isMac) app.dock?.hide(); });
    win.loadFile(path.join(__dirname, "..", "..", "views", "chats", "ChatView.html")).catch((e) => console.error("loading the chat failed", e));
    if (isMac) app.dock?.show().catch(() => {});
    wake().then((ok) => status(ok ? "ready" : "unreachable"));
  }

  ipcMain.on("chat:send", (_e, id, messages) => { reply(id, messages); });
  ipcMain.on("chat:stop", () => current?.controller.abort());
  ipcMain.on("chat:close", () => win?.close());
  nativeTheme.on("updated", () => win?.setBackgroundColor(ground()));
  app.on("before-quit", () => tunnel?.kill());

  return { open };
};
