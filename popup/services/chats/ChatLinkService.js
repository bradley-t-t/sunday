// The desktop's way to the Core, where every device's chats are kept: the gateway's chat calls
// (phone/CarGateway.py, /chat/...) through an SSH tunnel, which also hands over the key they ask for, so
// neither is kept on this computer. SUNDAY_CHATS and SUNDAY_CHATS_KEY name another gateway, for development.

const { spawn } = require("child_process");
const net = require("net");

const GATEWAY_PORT = 8795;
const CALL_MS = 30000;
// The far end lasts as long as this end's stdin, so it never outlives the program that opened it.
const FAR_END = 'echo "key $(cat ~/voice-assistant/data/phone_key)"; exec cat > /dev/null';

// A port nothing is using, for a tunnel of its own.
const freePort = () => new Promise((resolve, reject) => {
  const s = net.createServer();
  s.once("error", reject);
  s.listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => resolve(port)); });
});

module.exports = function chatLink(ssh) {
  let link = null;                 // a promise of { url, key, proc }

  async function open() {
    if (process.env.SUNDAY_CHATS) return { url: process.env.SUNDAY_CHATS, key: process.env.SUNDAY_CHATS_KEY || "" };
    const port = await freePort();
    const proc = spawn(process.platform === "win32" ? "ssh" : "/usr/bin/ssh", [
      "-T", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=15",
      "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2",
      "-L", `127.0.0.1:${port}:127.0.0.1:${GATEWAY_PORT}`, ssh, FAR_END,
    ], { stdio: ["overlapped", "overlapped", "ignore"], windowsHide: true });     // Windows' ssh says nothing until a plain pipe into it closes
    proc.stdin.on("error", () => {});
    return new Promise((resolve, reject) => {
      let said = "";
      proc.stdout.on("data", (d) => {
        said += d;
        const key = /^key (.*)\r?\n/m.exec(said)?.[1];
        if (key) resolve({ url: `http://127.0.0.1:${port}`, key, proc });
      });
      proc.on("error", reject);
      proc.on("exit", () => reject(new Error("no way to the Core")));
    });
  }

  function connect() {
    if (link) return link;
    const mine = link = open();
    const gone = () => { if (link === mine) link = null; };
    mine.then(({ proc }) => proc?.on("exit", gone), gone);
    return mine;
  }

  // `body` is a recording when it is a Buffer (WAV), and otherwise goes as JSON.
  // A call that doesn't get through is tried once more over a new tunnel. One the gateway refuses
  // throws with its `status`.
  async function call(where, body, signal) {
    const isWav = Buffer.isBuffer(body);
    for (let last = false; ; last = true) {
      const { url, key, proc } = await connect();
      try {
        const r = await fetch(url + where, {
          method: body ? "POST" : "GET", signal,
          headers: { "X-Sunday-Key": key, ...(body ? { "Content-Type": isWav ? "audio/wav" : "application/json" } : {}) },
          body: isWav ? body : body && JSON.stringify(body),
        });
        if (r.ok) return r;
        throw Object.assign(new Error(`the Core refused ${where.split("?")[0]}: ${r.status}`), { status: r.status });
      } catch (e) {
        if (e.status || last || signal?.aborted) throw e;
        proc?.kill();
        link = null;
      }
    }
  }

  const ask = async (where, body) => (await call(where, body, AbortSignal.timeout(CALL_MS))).json();

  // What happens in a reply past the first `after` things, each as [its number, the event].
  async function* events(reply, after, signal) {
    const r = await call(`/chat/events?reply=${encodeURIComponent(reply)}&after=${after}`, null, signal);
    let buf = "", number = after;
    for await (const chunk of r.body.pipeThrough(new TextDecoderStream())) {
      const lines = (buf + chunk).split("\n");
      buf = lines.pop();
      for (const line of lines) {
        if (line.startsWith("id:")) number = Number(line.slice(3));
        else if (line.startsWith("data:")) yield [number, JSON.parse(line.slice(5))];
      }
    }
  }

  const close = () => link?.then(({ proc }) => proc?.kill(), () => {});

  return { ask, events, close };
};
