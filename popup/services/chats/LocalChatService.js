// The chat window: Sunday as a local model on the PC, written to instead of spoken to, working on
// the computer the window is on. Each message runs Claude Code headless against that model, which
// gives it Claude Code's tools (shell, files, edits, search, the web); the session carries the conversation.
// The model is served by Magnitude on the PC (127.0.0.1:10100). Windows on the PC reaches it
// directly; the Mac reaches it through an SSH tunnel to the PC. When nothing answers, the service
// starts `magnitude serve` itself, so the chat never waits on anyone.

const { spawn, execFile } = require("child_process");
const fs = require("fs");
const net = require("net");
const os = require("os");
const path = require("path");
const { app, BrowserWindow, ipcMain, nativeTheme } = require("electron");

const MODEL_PORT = 10100;          // Magnitude on the PC
const TUNNEL_PORT = 18795;         // the Mac's end of the tunnel
const PC_SSH = "trentons-desktop";
const isMac = process.platform === "darwin";
const isWindows = process.platform === "win32";
const PROMPT = fs.readFileSync(path.join(__dirname, "..", "..", "constants", "prompts", "LocalChatPrompt.md"), "utf8").trim();
const MAGNITUDE = isWindows ? path.join(process.env.LOCALAPPDATA || "", "Programs", "Magnitude CLI", "magnitude.exe") : "";
const HOME = os.homedir();
const CLAUDE = (isWindows
  ? [path.join(HOME, ".local", "bin", "claude.exe")]
  : [path.join(HOME, ".local", "bin", "claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]).find((p) => fs.existsSync(p)) || "claude";

// What a step did, in a few words: the tool and the thing it worked on.
function stepLabel(name, input = {}) {
  const file = (p) => (p ? path.basename(String(p)) : "");
  const clip = (t, n = 80) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "\u2026" : s; };
  switch (name) {
    case "Bash": case "PowerShell": return input.description ? clip(input.description) : `Ran ${clip(input.command)}`;
    case "Read": return `Read ${file(input.file_path)}`;
    case "Write": return `Wrote ${file(input.file_path)}`;
    case "Edit": case "MultiEdit": return `Edited ${file(input.file_path)}`;
    case "Grep": return `Searched for ${clip(input.pattern, 50)}`;
    case "Glob": return `Looked for ${clip(input.pattern, 50)}`;
    case "WebFetch": return `Opened ${clip(input.url, 60)}`;
    case "WebSearch": return `Searched the web for ${clip(input.query, 50)}`;
    case "TodoWrite": case "TaskCreate": case "TaskUpdate": return "Planned the steps";
    case "Task": case "Agent": return `Worked on ${clip(input.description, 50)}`;
    default: return name.replace(/^mcp__[^_]+__/, "").replace(/_/g, " ");
  }
}

module.exports = function startLocalChat() {
  const origin = `http://127.0.0.1:${isMac ? TUNNEL_PORT : MODEL_PORT}`;
  const base = `${origin}/inference/v1`;
  let win = null;
  let tunnel = null;
  let model = "";
  let current = null;              // the reply being written: { id, proc }
  let session = "";                // the conversation, as Claude Code's session id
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

  // Claude Code's settings and its working folder, kept apart from the owner's own: started in the
  // home folder, it would read ~/.claude/settings.json as that folder's project settings and run
  // every one of the owner's hooks.
  const agentHome = () => {
    const dir = path.join(app.getPath("userData"), "agent");
    fs.mkdirSync(path.join(dir, "workspace"), { recursive: true });
    return dir;
  };

  async function reply(id, text, fresh) {
    if (fresh) session = "";
    current?.proc.kill();
    current = { id, proc: null };
    if (!(await wake())) { if (current?.id === id) current = null; send("chat:error", id, "unreachable"); return; }
    if (current?.id !== id) return;
    status("ready");
    const args = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
      "--permission-mode", "bypassPermissions", "--setting-sources", "user", "--disallowedTools", "Skill",
      "--model", model, "--append-system-prompt", PROMPT];
    if (session) args.push("--resume", session);
    const home = agentHome();
    const proc = spawn(CLAUDE, args, {
      cwd: path.join(home, "workspace"),
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
      env: {
        ...process.env,
        PATH: [process.env.PATH, isMac ? "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" : ""].filter(Boolean).join(path.delimiter),
        CLAUDE_CONFIG_DIR: home,
        ANTHROPIC_BASE_URL: `${origin}/inference/anthropic`,
        ANTHROPIC_AUTH_TOKEN: "local",
        ANTHROPIC_API_KEY: "",
        ANTHROPIC_MODEL: model,
        ANTHROPIC_DEFAULT_HAIKU_MODEL: model,
        ANTHROPIC_DEFAULT_SONNET_MODEL: model,
        ANTHROPIC_DEFAULT_OPUS_MODEL: model,
        MAX_THINKING_TOKENS: "0",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
        DISABLE_AUTOUPDATER: "1",
      },
    });
    current.proc = proc;
    proc.stdin.on("error", () => {});
    proc.stdin.end(text);
    let buf = "", said = false, errored = false, log = "";
    const handle = (e) => {
      if (e.type === "system" && e.subtype === "init" && e.session_id) session = e.session_id;
      else if (e.type === "stream_event") {
        const ev = e.event;
        if (ev.type === "content_block_start" && ev.content_block?.type === "text" && said) send("chat:token", id, "\n\n");
        if (ev.type === "content_block_delta" && ev.delta?.type === "text_delta") { said = true; send("chat:token", id, ev.delta.text); }
      } else if (e.type === "assistant") {
        for (const c of e.message?.content || []) if (c.type === "tool_use") send("chat:step", id, stepLabel(c.name, c.input));
      } else if (e.type === "result") {
        if (e.session_id) session = e.session_id;
        errored = !!e.is_error;
      }
    };
    proc.stdout.on("data", (d) => {
      buf += d.toString();
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i).trim();
        buf = buf.slice(i + 1);
        if (!line.startsWith("{")) continue;
        try { handle(JSON.parse(line)); } catch (_) {}
      }
    });
    proc.stderr.on("data", (d) => { log = (log + d.toString()).slice(-2000); });
    proc.on("error", (e) => { console.warn("starting Claude Code failed", e.message); });
    proc.on("close", async (code, signal) => {
      if (current?.proc === proc) current = null;
      if (signal || code === 0 && !errored) { send("chat:done", id); return; }
      console.warn("the reply failed", code, log.trim());
      send("chat:error", id, (await reachable()) ? "failed" : "unreachable");
    });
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
    win.on("closed", () => { current?.proc?.kill(); current = null; session = ""; win = null; if (isMac) app.dock?.hide(); });
    win.loadFile(path.join(__dirname, "..", "..", "views", "chats", "ChatView.html")).catch((e) => console.error("loading the chat failed", e));
    if (isMac) app.dock?.show().catch(() => {});
    wake().then((ok) => status(ok ? "ready" : "unreachable"));
  }

  ipcMain.on("chat:send", (_e, id, text, fresh) => { reply(id, text, fresh); });
  ipcMain.on("chat:stop", () => current?.proc?.kill());
  ipcMain.on("chat:close", () => win?.close());
  nativeTheme.on("updated", () => win?.setBackgroundColor(ground()));
  app.on("before-quit", () => tunnel?.kill());

  return { open };
};
