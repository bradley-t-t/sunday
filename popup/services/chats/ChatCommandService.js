// The chat engine as a command, which the iPhone's gateway (car/CarGateway.py) runs on the Core:
//
//   node ChatCommandService.js <data folder> list|open|delete|wake|reply   with a JSON object on stdin
//
// list, open and delete print one JSON line. wake gets the model ready and reply answers a message;
// both print a line for each thing that happens, the last of them {"type":"done"} or {"type":"error"}. A private chat's earlier lines come with its message
// and its folder goes when the command ends, so the Core keeps nothing of it.

const fs = require("fs");
const chatEngine = require("./ChatEngineService.js");

const SWEEP_AGE = 3600000;         // a private folder untouched this long was left by a crash

const [dataDir, what] = process.argv.slice(2);
const asked = JSON.parse(fs.readFileSync(0, "utf8") || "{}");
const print = (line) => process.stdout.write(`${JSON.stringify(line)}\n`);
const engine = chatEngine({ dataDir, onStatus: (status) => print({ type: "status", status }) });
const { store } = engine;

async function reply({ id, text, private: isPrivate, lines }) {
  const chat = isPrivate ? { lines: Array.isArray(lines) ? lines : [] } : store.read(id || "") || store.create(text);
  engine.sweep(SWEEP_AGE);
  const home = isPrivate ? engine.privateFolder() : "";
  if (!isPrivate) print({ type: "chat", id: chat.id, title: chat.title });
  const job = engine.reply({
    chat, text, home,
    on: {
      token: (t) => print({ type: "token", text: t }),
      step: (step) => print({ type: "step", text: step }),
      file: (file) => print({ type: "file", text: file }),
    },
  });
  for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, job.stop);
  const trouble = await job.done;
  engine.close();
  if (home) engine.removeNow(home);
  print(trouble ? { type: "error", why: trouble } : { type: "done" });
}

async function wake() {
  const ready = await engine.wake();
  engine.close();
  if (ready) print({ type: "status", status: "ready" });
  print(ready ? { type: "done" } : { type: "error", why: "unreachable" });
}

if (what === "reply" || what === "wake") (what === "wake" ? wake() : reply(asked)).then(() => process.exit(0));
else {
  if (what === "delete") store.remove(asked.id || "");
  print(what === "open" ? { chat: store.read(asked.id || "") } : { chats: store.list() });
}
