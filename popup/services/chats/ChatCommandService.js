// The chats as a command, which the gateway (phone/CarGateway.py) runs on the Core for every device:
//
//   node ChatCommandService.js <data folder> <what>   with a JSON object on stdin
//
// `key` in that object is the private chats' (ChatVaultService.js). Without it they aren't there, and a message for one prints
// {"locked":true}, or ends as "locked". vault makes the lock.
// list, open and delete print one JSON line, the list with every model there is, and so do the three a desktop's reply needs: begin puts
// a message and its empty answer in a chat and prints the chat as it was before them, finish fills the
// answer in, and import takes in a whole chat. wake gets the model ready and reply answers a message;
// both print a line for each thing that happens ("answer" puts its text in place of the tokens before
// it, when an answer that was cut off starts over), the last of them {"type":"done"} or {"type":"error"}.

const fs = require("fs");
const chatEngine = require("./ChatEngineService.js");
const { MODELS } = require("../../constants/chats/ChatModelConstants.js");

const [dataDir, what] = process.argv.slice(2);
const asked = JSON.parse(fs.readFileSync(0, "utf8") || "{}");
const print = (line) => process.stdout.write(`${JSON.stringify(line)}\n`);
const engine = chatEngine({ dataDir, key: asked.key, onStatus: (status) => print({ type: "status", status }) });
const { store } = engine;
const { answerLine, modelIn } = chatEngine;

const isLocked = (isPrivate) => !!isPrivate && !store.isOpen();

async function reply({ id, text, model, private: isPrivate }) {
  if (isLocked(isPrivate)) return print({ type: "error", why: "locked" });
  const chat = store.read(id || "") || store.create(text, !!isPrivate);
  engine.sweep();
  store.sweepWork();
  print({ type: "chat", id: chat.id, title: chat.title });
  const job = engine.reply({
    chat, text, model,
    save: () => store.save(chat),
    on: {
      token: (t) => print({ type: "token", text: t }),
      answer: (t) => print({ type: "answer", text: t }),
      step: (step) => print({ type: "step", text: step }),
      file: (file) => print({ type: "file", text: file }),
    },
  });
  for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, job.stop);
  const trouble = await job.done;
  engine.close();
  print(trouble ? { type: "error", why: trouble } : { type: "done" });
}

async function wake({ model, private: isPrivate }) {
  const ready = await engine.wake(modelIn({ private: isPrivate }, model).id);
  engine.close();
  if (ready) print({ type: "status", status: "ready" });
  print(ready ? { type: "done" } : { type: "error", why: "unreachable" });
}

function begin({ id, text, model, private: isPrivate, place, reply }) {
  if (isLocked(isPrivate)) return { locked: true };
  const chat = store.read(id || "") || store.create(text, !!isPrivate);
  const before = { ...chat, lines: [...chat.lines] };
  chat.model = modelIn(chat, model).id;
  chat.lines.push({ who: "you", text }, { ...answerLine(chat.model, place), reply });
  store.save(chat);
  return { chat: before };
}

// An answer given up on can still arrive whole, so its line is found by its reply and not by its place.
function finish({ id, reply, answer, session, trouble, private: isPrivate }) {
  if (isLocked(isPrivate)) return { locked: true };
  const chat = store.read(id || "");
  const line = chat?.lines.find((l) => l.reply === reply);
  if (!line) return { found: false };
  // `slip` marks a roleplay reply the story's next turn is told to put right (StoryUtility.js).
  const { text, steps, files, model = line.model, slip } = answer;
  Object.assign(line, { text, steps, files, model, slip, trouble: trouble || undefined });
  chat.session = session || null;
  store.save(chat);
  return { found: true };
}

function take({ chat }) {
  if (isLocked(chat.private)) return { found: false };
  if (!store.read(chat.id)) store.save(chat, chat.updated);
  return { found: !!store.read(chat.id) };
}

const ANSWERS = {
  begin, finish, import: take,
  open: ({ id }) => ({ chat: store.read(id || "") }),
  vault: ({ vault, key }) => ({ made: store.lock(vault, key) }),
  list: () => {
    store.settle();
    return { chats: store.list(), models: MODELS, vault: store.vault(), open: store.isOpen() };
  },
};

if (what === "reply" || what === "wake") (what === "wake" ? wake(asked) : reply(asked)).then(() => process.exit(0));
else {
  if (what === "delete") store.remove(asked.id || "");
  print(ANSWERS[what === "delete" ? "list" : what](asked));
}
