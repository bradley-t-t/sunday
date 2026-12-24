// One reply of the desktop chat's, in a process of its own, so quitting or updating the app doesn't end
// it. LocalChatService.js starts it as `ChatHostService.js <data folder>` and sends it { ssh, reply,
// chat, text, model, key }, the key only for a private chat. It writes the reply on this computer and hands the Core each thing that happens, where
// any device can follow it, and the whole answer at the end. The Core's answers say when to stop.

const { spawn } = require("child_process");
const chatEngine = require("./ChatEngineService.js");
const chatLink = require("./ChatLinkService.js");

const BUSY_MS = 120, QUIET_MS = 600;   // how soon the Core hears more, with something to tell and without
const FINISH_TRIES = 240;              // an answer the Core can't take yet (asleep, offline) is kept this
const FINISH_WAIT_MS = 15000;          // many tries, this far apart

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function host(dataDir, { ssh, reply, chat, text, model, key }) {
  const link = chatLink(ssh);
  const events = [];
  let sent = 0, told = "", over = false, wake = () => {};
  const add = (event) => { events.push(event); wake(); };
  const engine = chatEngine({ dataDir, onStatus: (status) => add({ type: "status", status }) });
  // An idle Mac stays awake for as long as this process runs.
  if (process.platform === "darwin") spawn("/usr/bin/caffeinate", ["-i", "-w", String(process.pid)], { stdio: "ignore" }).on("error", () => {});
  const job = engine.reply({
    chat, text, model,
    on: {
      token: (t) => add({ type: "token", text: t }),
      answer: (t) => add({ type: "answer", text: t }),
      step: (step) => add({ type: "step", text: step }),
      file: (file) => add({ type: "file", text: file }),
    },
  });
  for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, job.stop);
  const done = job.done.then((trouble) => { over = true; wake(); return trouble; });

  while (!over) {
    const heard = new Promise((resolve) => { wake = resolve; });
    try {
      const answer = await link.ask("/chat/push", { reply, id: chat.id, private: chat.private, key, from: sent, events: events.slice(sent) });
      sent = answer.have;
      if (answer.told) { told = answer.told; job.stop(); await done; }
    } catch (_) { await sleep(QUIET_MS); }
    if (over) break;
    if (events.length > sent) await sleep(BUSY_MS);
    else { await Promise.race([heard, sleep(QUIET_MS)]); await sleep(BUSY_MS); }
  }

  const trouble = await done;
  engine.close();
  for (let i = 0; told !== "delete" && i < FINISH_TRIES; i++) {
    try {
      await link.ask("/chat/finish", { reply, id: chat.id, private: chat.private, key, from: sent, events: events.slice(sent), answer: job.answer, session: chat.session, trouble });
      break;
    } catch (e) {
      if (e.status === 404) told = "delete";
      else await sleep(FINISH_WAIT_MS);
    }
  }
  if (told === "delete") await engine.store.removeWork(chat.id);
  link.close();
}

delete process.env.ELECTRON_RUN_AS_NODE;       // not for the programs a reply runs
process.once("message", (message) => host(process.argv[2], message).then(() => process.exit(0), () => process.exit(1)));
