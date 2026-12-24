// The chats, kept on the Core until they are deleted. A saved one is a JSON file in chats/ with its
// title, its lines, the model that last answered and the Claude Code session that last carried it. A private one is a folder of its
// own in private/: the chat, sealed with a key only that folder holds. Deleting it overwrites the key
// first, so no copy of the chat that the disk still holds can be read.
// Every computer that writes a chat's replies has a folder for it in work/: what Claude Code keeps of
// a saved chat, and the files the replies wrote there.

const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const { modelOf } = require("../../constants/chats/ChatModelConstants.js");

const ID = /^[0-9a-z]+$/;
const TITLE_LENGTH = 60;
const KEY_LENGTH = 32, IV_LENGTH = 12, TAG_LENGTH = 16;

const seal = (key, text) => {
  const iv = crypto.randomBytes(IV_LENGTH);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, iv);
  const body = Buffer.concat([cipher.update(text, "utf8"), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), body]);
};
const unseal = (key, data) => {
  const open = crypto.createDecipheriv("aes-256-gcm", key, data.subarray(0, IV_LENGTH));
  open.setAuthTag(data.subarray(IV_LENGTH, IV_LENGTH + TAG_LENGTH));
  return open.update(data.subarray(IV_LENGTH + TAG_LENGTH), undefined, "utf8") + open.final("utf8");
};

const REMOVE = { recursive: true, force: true, maxRetries: 10, retryDelay: 200 };

// A chat or an answer saved with no model is the local model's.
function withModels(chat) {
  chat.model = modelOf(chat.model).id;
  for (const line of chat.lines) if (line.who === "sunday") line.model ||= modelOf().id;
  return chat;
}

module.exports = function chatStore(dataDir) {
  const dir = path.join(dataDir, "chats"), privateDir = path.join(dataDir, "private"), workDir = path.join(dataDir, "work");
  const file = (id) => path.join(dir, `${id}.json`);
  const folder = (id) => path.join(privateDir, id);
  const keyFile = (id) => path.join(folder(id), "key");
  const sealed = (id) => path.join(folder(id), "chat");
  const work = (id) => path.join(workDir, id);

  function read(id) {
    if (!ID.test(id)) return null;
    try {
      if (fs.existsSync(folder(id))) return withModels(JSON.parse(unseal(fs.readFileSync(keyFile(id)), fs.readFileSync(sealed(id)))));
      return withModels(JSON.parse(fs.readFileSync(file(id), "utf8")));
    } catch (e) {
      if (e.code !== "ENOENT") console.warn("reading a chat failed", e.code || e.name);
      return null;
    }
  }

  const names = (from) => { try { return fs.readdirSync(from); } catch (_) { return []; } };

  function list() {
    const ids = [...names(dir).filter((n) => n.endsWith(".json")).map((n) => n.slice(0, -5)), ...names(privateDir)];
    return ids.map(read).filter(Boolean)
      .map(({ id, title, updated, private: isPrivate, model, lines }) => ({ id, title, updated, private: !!isPrivate, model, lines: lines.length }))
      .sort((a, b) => b.updated - a.updated);
  }

  function create(text, isPrivate = false) {
    const line = text.replace(/\s+/g, " ").trim();
    const title = line.length > TITLE_LENGTH ? `${line.slice(0, TITLE_LENGTH - 1).trimEnd()}…` : line;
    return { id: Date.now().toString(36), title, private: isPrivate, session: null, updated: Date.now(), lines: [] };
  }

  // A private chat's key, made with its folder.
  function keyOf(id) {
    if (!fs.existsSync(keyFile(id))) {
      fs.mkdirSync(folder(id), { recursive: true, mode: 0o700 });
      fs.writeFileSync(keyFile(id), crypto.randomBytes(KEY_LENGTH), { mode: 0o600 });
    }
    return fs.readFileSync(keyFile(id));
  }

  // Written beside the file and moved over it, so a crash never leaves half a chat.
  function save(chat, updated = Date.now()) {
    chat.updated = updated;
    const to = chat.private ? sealed(chat.id) : file(chat.id);
    try {
      const text = JSON.stringify(chat);
      const data = chat.private ? seal(keyOf(chat.id), text) : text;
      fs.mkdirSync(path.dirname(to), { recursive: true });
      fs.writeFileSync(`${to}.new`, data);
      fs.renameSync(`${to}.new`, to);
    } catch (e) { console.warn("saving a chat failed", e.message); }
  }

  function removePrivate(id) {
    try {
      const key = fs.openSync(keyFile(id), "r+");
      fs.writeSync(key, crypto.randomBytes(KEY_LENGTH));
      fs.fsyncSync(key);
      fs.closeSync(key);
    } catch (e) { if (e.code !== "ENOENT") console.warn("overwriting a private chat's key failed", e.code); }
    fs.rmSync(folder(id), REMOVE);
  }

  const removeWork = (id) => fs.promises.rm(work(id), REMOVE).catch((e) => console.warn("removing a chat's work failed", e.code));

  function remove(id) {
    if (!ID.test(id)) return;
    if (fs.existsSync(folder(id))) removePrivate(id);
    fs.rmSync(file(id), { force: true });
    // Last, and tried only briefly: a program a reply left running may still write there. sweepWork or prune gets what stays.
    try { fs.rmSync(work(id), { ...REMOVE, maxRetries: 2 }); } catch (e) { console.warn("removing a chat's work failed", e.code); }
  }

  // Removes the work of chats deleted from here. Only for the Core, which has every chat; a chat is saved before its work begins.
  function sweepWork() {
    for (const id of names(workDir)) if (!fs.existsSync(file(id)) && !fs.existsSync(folder(id))) removeWork(id);
  }

  // Removes this computer's work on every chat that isn't in `ids`, the Core's chats as of `asked`.
  function prune(ids, asked) {
    for (const id of names(workDir)) {
      if (ids.includes(id)) continue;
      try { if (fs.statSync(work(id)).birthtimeMs < asked) removeWork(id); } catch (_) {}
    }
  }

  return { read, list, create, save, remove, work, removeWork, sweepWork, prune };
};
