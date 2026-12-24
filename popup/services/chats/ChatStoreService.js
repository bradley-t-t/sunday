// The chats, kept on the Core until they are deleted. A saved one is a JSON file in chats/ with its
// title, its lines, the model that last answered and the Claude Code session that last carried it. A private one is a folder of its
// own in private/: the chat, sealed with a key of its own, and that key, sealed with the vault's (ChatVaultService.js), which is
// never kept. vault.json says how the owner's passphrase opens the vault. Deleting a private chat overwrites its key
// first, so no copy of the chat that the disk still holds can be read.
// Every computer that writes a saved chat's replies has a folder for it in work/: what Claude Code keeps of
// the chat, and the files the replies wrote there.

const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const { modelOf } = require("../../constants/chats/ChatModelConstants.js");
const { KEY_LENGTH, seal, unseal, opened } = require("./ChatVaultService.js");

const ID = /^[0-9a-z]+$/;
const TITLE_LENGTH = 60;
const IV_LENGTH = 12, TAG_LENGTH = 16;

const REMOVE = { recursive: true, force: true, maxRetries: 10, retryDelay: 200 };

// A chat or an answer saved with no model is the local model's.
function withModels(chat) {
  chat.model = modelOf(chat.model).id;
  for (const line of chat.lines) if (line.who === "sunday") line.model ||= modelOf().id;
  return chat;
}

// `key` is the vault's, given by the device that asks. Without it, or with another, there are no private chats here.
module.exports = function chatStore(dataDir, key = "") {
  const dir = path.join(dataDir, "chats"), privateDir = path.join(dataDir, "private"), workDir = path.join(dataDir, "work");
  const file = (id) => path.join(dir, `${id}.json`);
  const folder = (id) => path.join(privateDir, id);
  const keyFile = (id) => path.join(folder(id), "key");
  const sealed = (id) => path.join(folder(id), "chat");
  const work = (id) => path.join(workDir, id);
  const vaultFile = path.join(dataDir, "vault.json");

  function vault() {
    try { return JSON.parse(fs.readFileSync(vaultFile, "utf8")); } catch (e) {
      if (e.code !== "ENOENT") throw e;
      return null;
    }
  }
  let vaultKey = opened(vault(), key);
  const isOpen = () => !!vaultKey;

  // Written beside the file, onto the disk, and moved over it, so a crash never leaves half of one.
  function put(to, data) {
    fs.mkdirSync(path.dirname(to), { recursive: true, mode: 0o700 });
    fs.writeFileSync(`${to}.new`, data, { mode: 0o600, flush: true });
    fs.renameSync(`${to}.new`, to);
  }

  function readPrivate(id) {
    if (!vaultKey) return null;
    const own = unseal(vaultKey, fs.readFileSync(keyFile(id)), id);
    return JSON.parse(unseal(own, fs.readFileSync(sealed(id)), id).toString("utf8"));
  }

  function read(id) {
    if (!ID.test(id)) return null;
    try {
      if (fs.existsSync(folder(id))) {
        const chat = readPrivate(id);
        return chat && withModels(chat);
      }
      return withModels(JSON.parse(fs.readFileSync(file(id), "utf8")));
    } catch (e) {
      if (e.code !== "ENOENT") console.warn("reading a chat failed", e.code || e.name);
      return null;
    }
  }

  const names = (from) => { try { return fs.readdirSync(from); } catch (_) { return []; } };

  function list() {
    const ids = [...names(dir).filter((n) => n.endsWith(".json")).map((n) => n.slice(0, -5)), ...(vaultKey ? names(privateDir).filter((n) => ID.test(n)) : [])];
    return ids.map(read).filter(Boolean)
      .map(({ id, title, updated, private: isPrivate, model, lines }) => ({ id, title, updated, private: !!isPrivate, model, lines: lines.length }))
      .sort((a, b) => b.updated - a.updated);
  }

  function create(text, isPrivate = false) {
    const line = text.replace(/\s+/g, " ").trim();
    const title = line.length > TITLE_LENGTH ? `${line.slice(0, TITLE_LENGTH - 1).trimEnd()}…` : line;
    return { id: Date.now().toString(36), title, private: isPrivate, session: null, updated: Date.now(), lines: [] };
  }

  // A private chat's own key, made with its folder. Private chats are never kept without the vault's key.
  function keyOf(id) {
    if (!vaultKey) throw new Error("the private chats are locked");
    if (!fs.existsSync(keyFile(id))) put(keyFile(id), seal(vaultKey, crypto.randomBytes(KEY_LENGTH), id));
    return unseal(vaultKey, fs.readFileSync(keyFile(id)), id);
  }

  function save(chat, updated = Date.now()) {
    chat.updated = updated;
    try {
      const text = JSON.stringify(chat);
      if (chat.private) put(sealed(chat.id), seal(keyOf(chat.id), text, chat.id));
      else put(file(chat.id), text);
    } catch (e) { console.warn("saving a chat failed", chat.private ? e.code || e.name : e.message); }
  }

  // Makes the vault, once, and puts the private chats that were kept with their key beside them in it.
  // False when there is a vault already.
  function lock(made, itsKey) {
    if (!opened(made, itsKey)) throw new Error("not the vault's key");
    if (vault()) return false;
    put(vaultFile, JSON.stringify(made));
    vaultKey = opened(made, itsKey);
    settle();
    return true;
  }

  // Each chat sealed anew is written in a folder beside its old one, read back, and moved into its place once the
  // old key is overwritten. One a crash left halfway is taken up again. Never two of these at once.
  function settle() {
    if (!vaultKey) return;
    for (const name of names(privateDir)) {
      const id = name.replace(/\.moved$/, ""), moved = `${folder(id)}.moved`;
      if (!ID.test(id)) continue;
      try {
        if (fs.existsSync(folder(id))) {
          const old = fs.readFileSync(keyFile(id));
          if (old.length !== KEY_LENGTH) continue;
          const text = openOld(old, fs.readFileSync(sealed(id))), own = crypto.randomBytes(KEY_LENGTH);
          fs.rmSync(moved, REMOVE);
          put(path.join(moved, "key"), seal(vaultKey, own, id));
          put(path.join(moved, "chat"), seal(own, text, id));
          if (!unseal(own, fs.readFileSync(path.join(moved, "chat")), id).equals(text)) throw new Error("not read back");
          removePrivate(id);
          fs.rmSync(work(id), REMOVE);
        }
        if (fs.existsSync(moved)) fs.renameSync(moved, folder(id));
      } catch (e) { console.warn("putting a private chat in the vault failed", e.code || e.name); }
    }
  }

  // A chat from before the vault: its tag came before its text.
  function openOld(old, data) {
    const open = crypto.createDecipheriv("aes-256-gcm", old, data.subarray(0, IV_LENGTH));
    open.setAuthTag(data.subarray(IV_LENGTH, IV_LENGTH + TAG_LENGTH));
    return Buffer.concat([open.update(data.subarray(IV_LENGTH + TAG_LENGTH)), open.final()]);
  }

  function removePrivate(id) {
    try {
      const old = fs.openSync(keyFile(id), "r+");
      fs.writeSync(old, crypto.randomBytes(fs.fstatSync(old).size));
      fs.fsyncSync(old);
      fs.closeSync(old);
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

  return { vault, lock, settle, isOpen, read, list, create, save, remove, work, removeWork, sweepWork, prune };
};
