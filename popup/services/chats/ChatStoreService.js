// The chats, kept in the app's data folder until they are deleted. A saved one is a JSON file in
// chats/ with its title, its lines and the Claude Code session that carries it. A private one is a
// folder of its own in private/: the chat, sealed with a key only that folder holds, and the files
// its replies wrote there. Deleting it overwrites the key first, so no copy of the chat that the disk
// still holds can be read.

const { execFile } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");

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

module.exports = function chatStore(dataDir, sessions) {
  const dir = path.join(dataDir, "chats"), privateDir = path.join(dataDir, "private");
  const file = (id) => path.join(dir, `${id}.json`);
  const folder = (id) => path.join(privateDir, id);
  const keyFile = (id) => path.join(folder(id), "key");
  const sealed = (id) => path.join(folder(id), "chat");

  function read(id) {
    if (!ID.test(id)) return null;
    try {
      if (fs.existsSync(folder(id))) return JSON.parse(unseal(fs.readFileSync(keyFile(id)), fs.readFileSync(sealed(id))));
      return JSON.parse(fs.readFileSync(file(id), "utf8"));
    } catch (e) {
      if (e.code !== "ENOENT") console.warn("reading a chat failed", e.code || e.name);
      return null;
    }
  }

  const names = (from) => { try { return fs.readdirSync(from); } catch (_) { return []; } };

  function list() {
    const ids = [...names(dir).filter((n) => n.endsWith(".json")).map((n) => n.slice(0, -5)), ...names(privateDir)];
    return ids.map(read).filter(Boolean)
      .map(({ id, title, updated, private: isPrivate }) => ({ id, title, updated, private: !!isPrivate }))
      .sort((a, b) => b.updated - a.updated);
  }

  function create(text, isPrivate = false) {
    const line = text.replace(/\s+/g, " ").trim();
    const title = line.length > TITLE_LENGTH ? `${line.slice(0, TITLE_LENGTH - 1).trimEnd()}…` : line;
    return { id: Date.now().toString(36), title, private: isPrivate, session: "", updated: Date.now(), lines: [] };
  }

  // A private chat's key, made with its folder.
  function keyOf(id) {
    if (!fs.existsSync(keyFile(id))) {
      // Kept out of the Mac's backups, where a deleted chat would live on.
      if (process.platform === "darwin" && !fs.existsSync(privateDir)) {
        fs.mkdirSync(privateDir, { recursive: true, mode: 0o700 });
        execFile("/usr/bin/tmutil", ["addexclusion", privateDir], (e) => { if (e) console.warn("keeping private chats out of backups failed", e.message); });
      }
      fs.mkdirSync(folder(id), { recursive: true, mode: 0o700 });
      fs.writeFileSync(keyFile(id), crypto.randomBytes(KEY_LENGTH), { mode: 0o600 });
    }
    return fs.readFileSync(keyFile(id));
  }

  // Written beside the file and moved over it, so a crash never leaves half a chat.
  function save(chat) {
    if (chat.deleted) return;
    chat.updated = Date.now();
    const to = chat.private ? sealed(chat.id) : file(chat.id);
    try {
      const text = JSON.stringify(chat);
      const data = chat.private ? seal(keyOf(chat.id), text) : text;
      fs.mkdirSync(path.dirname(to), { recursive: true });
      fs.writeFileSync(`${to}.new`, data);
      fs.renameSync(`${to}.new`, to);
    } catch (e) { console.warn("saving a chat failed", e.message); }
  }

  // Claude Code's own record of a session, which it clears after a month.
  function transcript(session) {
    if (!session) return "";
    try {
      return fs.readdirSync(sessions).map((p) => path.join(sessions, p, `${session}.jsonl`)).find((f) => fs.existsSync(f)) || "";
    } catch (_) { return ""; }
  }

  function removePrivate(id) {
    try {
      const key = fs.openSync(keyFile(id), "r+");
      fs.writeSync(key, crypto.randomBytes(KEY_LENGTH));
      fs.fsyncSync(key);
      fs.closeSync(key);
    } catch (e) { if (e.code !== "ENOENT") console.warn("overwriting a private chat's key failed", e.code); }
    fs.rmSync(folder(id), { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  }

  function remove(id) {
    if (ID.test(id) && fs.existsSync(folder(id))) return removePrivate(id);
    const chat = read(id);
    if (!chat) return;
    const record = transcript(chat.session);
    if (record) {
      fs.rmSync(record, { force: true });
      fs.rmSync(record.replace(/\.jsonl$/, ""), { recursive: true, force: true });
    }
    fs.rmSync(file(id), { force: true });
  }

  return { read, list, create, save, transcript, remove, folder };
};
