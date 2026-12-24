// The local model on the PC: the way to it, its server started when nothing answers, and the short
// questions it is asked before a reply.

const { spawn, execFile } = require("child_process");
const fs = require("fs");
const net = require("net");
const os = require("os");
const path = require("path");
const { isWindows, GATE_MS, GATE_LINES, GATE_LINE_MAX } = require("../../constants/chats/ChatConstants.js");
const { modelOf } = require("../../constants/chats/ChatModelConstants.js");
const { SEARCH_GATE } = require("./ChatPromptService.js");

const MODEL_PORT = 10100;          // the local model on the PC
const PC_SSH = "trentons-desktop";
const SERVE_MODEL = isWindows ? path.join(os.homedir(), ".claude", "skills", "locust", "serve-model.cmd") : "";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// A port nothing is using, for a tunnel of its own.
const freePort = () => new Promise((resolve, reject) => {
  const s = net.createServer();
  s.once("error", reject);
  s.listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => resolve(port)); });
});

// tunnelPort is this end of the tunnel, any free one when it is 0; onStatus hears "waking" while the
// model is being started.
module.exports = function chatLocalModel({ tunnelPort, onStatus }) {
  let port = isWindows ? MODEL_PORT : tunnelPort;
  let tunnel = null;
  let served = "";                 // the local model's own name on the PC
  let waking = null;
  let closed = false;
  const origin = () => `http://127.0.0.1:${port}`;
  const base = () => `${origin()}/inference/v1`;

  async function reachable() {
    if (!port) return false;
    try {
      const r = await fetch(`${base()}/models`, { headers: { Authorization: "Bearer local" }, signal: AbortSignal.timeout(3000) });
      if (!r.ok) return false;
      const ids = ((await r.json()).data || []).map((m) => m.id);
      served = ids[0] || "";
      return !!served;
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

  async function openTunnel() {
    if (isWindows || tunnel || closed) return;
    if (!port) port = await freePort();
    const proc = spawn("/usr/bin/ssh", [
      "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=15",
      "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2",
      "-L", `127.0.0.1:${port}:127.0.0.1:${MODEL_PORT}`, PC_SSH,
    ], { stdio: "ignore" });
    tunnel = proc;
    const gone = () => { if (tunnel === proc) tunnel = null; };
    proc.on("exit", gone);
    proc.on("error", (e) => { console.warn("the chat tunnel failed", e.message); gone(); });
  }

  // The model's server on the PC, started where it lives: as a detached process on Windows, and over SSH
  // through WMI from the Mac, so it outlives the connection that started it.
  function startServe() {
    if (isWindows) {
      if (!fs.existsSync(SERVE_MODEL)) return;
      spawn("cmd.exe", ["/c", SERVE_MODEL], { detached: true, stdio: "ignore", windowsHide: true }).unref();
      return;
    }
    const ps = [
      '$cmd="cmd.exe /c `"$env:USERPROFILE\\.claude\\skills\\locust\\serve-model.cmd`""',
      "Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$cmd; CurrentDirectory=$env:USERPROFILE} | Out-Null",
    ].join("; ");
    const enc = Buffer.from(ps, "utf16le").toString("base64");
    execFile("/usr/bin/ssh", ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15", PC_SSH, `powershell -NoProfile -EncodedCommand ${enc}`],
      { timeout: 60000 }, (e) => { if (e) console.warn("starting the model failed", e.message); });
  }

  // Ready when the local model answers; otherwise opens the way to it, starts it, and waits for it.
  // Claude is always ready.
  async function wake(id) {
    if (!modelOf(id).local) return true;
    if (waking) return waking;
    waking = (async () => {
      if (await reachable()) return true;
      if (!isWindows) {
        await openTunnel();
        for (let i = 0; i < 80 && tunnel && !(await portOpen(port)); i++) await sleep(250);
        if (await reachable()) return true;
      }
      onStatus("waking");
      startServe();
      for (let i = 0; i < 240 && !closed; i++) {
        await sleep(1000);
        if (!isWindows && !tunnel) await openTunnel();
        if (await reachable()) return true;
      }
      return false;
    })().finally(() => { waking = null; });
    return waking;
  }

  // The local model's one-line answer to a gate's question, "" when it gives none.
  async function localGate(gate, question, most) {
    try {
      const r = await fetch(`${base()}/chat/completions`, {
        method: "POST",
        signal: AbortSignal.timeout(GATE_MS),
        headers: { "Content-Type": "application/json", Authorization: "Bearer local" },
        body: JSON.stringify({
          model: served, temperature: 0, max_tokens: most, chat_template_kwargs: { enable_thinking: false },
          messages: [{ role: "system", content: gate }, { role: "user", content: question }],
        }),
      });
      return r.ok ? (await r.json()).choices?.[0]?.message?.content || "" : "";
    } catch (_) { return ""; }
  }

  // What to look up on the web before the local model answers, "" for nothing. Left to itself, it often
  // answers such a message without a search.
  async function queryFor(lines, text) {
    const day = (ahead) => new Date(Date.now() + ahead * 864e5).toDateString();
    const said = lines.slice(-GATE_LINES).filter((l) => l.text).map((l) => `${l.who === "you" ? "Person" : "Assistant"}: ${l.text.slice(0, GATE_LINE_MAX)}`).join("\n");
    const answer = await localGate(SEARCH_GATE, `Today is ${day(0)}. Tomorrow is ${day(1)}.\n${said ? `Earlier messages:\n${said}\n` : ""}Last message:\n${text}`, 60);
    return /^\W*search:\s*(.+)/i.exec(answer)?.[1].trim() || "";
  }

  // What Claude Code is told of the model it runs: the one on the PC, or Claude with the owner's sign-in.
  // Claude overloaded is asked twice more, not for minutes.
  const modelEnv = (token) => (token ? { CLAUDE_CODE_OAUTH_TOKEN: token, CLAUDE_CODE_MAX_RETRIES: "2" } : {
    ANTHROPIC_BASE_URL: `${origin()}/inference`,
    ANTHROPIC_AUTH_TOKEN: "local",
    ANTHROPIC_API_KEY: "",
    ANTHROPIC_MODEL: served,
    ANTHROPIC_DEFAULT_HAIKU_MODEL: served,
    ANTHROPIC_DEFAULT_SONNET_MODEL: served,
    ANTHROPIC_DEFAULT_OPUS_MODEL: served,
    ENABLE_TOOL_SEARCH: "false",               // it has every tool in front of it, and looks for none
    // It thinks before it answers unless a request turns that off, and at the PC's speed a reply spent
    // thinking runs out before it says a word. Told not to think, Claude Code leaves thinking out of the
    // request, so every request is sent with it turned off, and with no effort setting, which the PC refuses
    // beside that.
    CLAUDE_CODE_EXTRA_BODY: JSON.stringify({ thinking: { type: "disabled" } }),
    CLAUDE_CODE_EFFORT_LEVEL: "unset",
  });

  function close() {
    closed = true;
    tunnel?.kill();
  }

  return { wake, reachable, localGate, queryFor, modelEnv, served: () => served, close };
};
