// The saved chats: one JSON file each in the app's data folder, with its title, its lines and the
// Claude Code session that carries it. A private chat is never handed to this file.

const fs = require("fs");
const path = require("path");

const ID = /^[0-9a-z]+$/;
const TITLE_LENGTH = 60;

module.exports = function chatStore(dir, sessions) {
  const file = (id) => path.join(dir, `${id}.json`);

  function read(id) {
    if (!ID.test(id)) return null;
    try { return JSON.parse(fs.readFileSync(file(id), "utf8")); } catch (e) {
      if (e.code !== "ENOENT") console.warn("reading a chat failed", e.message);
      return null;
    }
  }

  function list() {
    let names = [];
    try { names = fs.readdirSync(dir); } catch (_) { return []; }
    return names.filter((n) => n.endsWith(".json")).map((n) => read(n.slice(0, -5))).filter(Boolean)
      .map(({ id, title, updated }) => ({ id, title, updated }))
      .sort((a, b) => b.updated - a.updated);
  }

  function create(text) {
    const line = text.replace(/\s+/g, " ").trim();
    const title = line.length > TITLE_LENGTH ? `${line.slice(0, TITLE_LENGTH - 1).trimEnd()}…` : line;
    return { id: Date.now().toString(36), title, session: "", updated: Date.now(), lines: [] };
  }

  // Written beside the file and moved over it, so a crash never leaves half a chat.
  function save(chat) {
    if (chat.deleted) return;
    chat.updated = Date.now();
    try {
      fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(`${file(chat.id)}.new`, JSON.stringify(chat));
      fs.renameSync(`${file(chat.id)}.new`, file(chat.id));
    } catch (e) { console.warn("saving a chat failed", e.message); }
  }

  // Claude Code's own record of a session, which it clears after a month.
  function transcript(session) {
    if (!session) return "";
    try {
      return fs.readdirSync(sessions).map((p) => path.join(sessions, p, `${session}.jsonl`)).find((f) => fs.existsSync(f)) || "";
    } catch (_) { return ""; }
  }

  function remove(id) {
    const chat = read(id);
    if (!chat) return;
    const record = transcript(chat.session);
    if (record) {
      fs.rmSync(record, { force: true });
      fs.rmSync(record.replace(/\.jsonl$/, ""), { recursive: true, force: true });
    }
    fs.rmSync(file(id), { force: true });
  }

  return { read, list, create, save, transcript, remove };
};
