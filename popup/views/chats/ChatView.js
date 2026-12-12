// Sunday's chat app: the chats on the left, the open one in the middle, and on the right how Sunday
// is, the files it wrote and the steps it took. The chats are the same on every device, and a reply goes
// on while another chat is open.
// Private Mode has chats of its own, listed only while it is on; switching it either way starts a new one.
// Enter sends, Shift+Enter starts a new line, Escape stops a reply, and Cmd/Ctrl+N starts over.

const $ = (id) => document.getElementById(id);
const [scroller, column, empty, input, go, hint] = ["lines", "column", "empty", "input", "go", "hint"].map($);
const isMac = window.chat.platform === "darwin";
const SEND = '<svg viewBox="0 0 14 14"><path d="M7 12V2M2.5 6.5 7 2l4.5 4.5"/></svg>';
const STOP = '<svg viewBox="0 0 14 14"><rect x="3.5" y="3.5" width="7" height="7" rx="1.5" fill="currentColor"/></svg>';
const STATUS = { ready: "Ready", waking: "Waking Up", unreachable: "Out of Reach" };
const TROUBLE = {
  unreachable: "Sunday is out of reach right now. The computer she runs on may be asleep or off.",
  failed: "Something went wrong with that one. Try it again.",
  unsent: "That one didn't reach Sunday. Try it again.",
};
const NARROW = [["side-off", 760], ["detail-off", 1060]];   // a window this narrow has no room for the panel

let chats = [];          // the chats, private ones too, newest first
let openId = "";         // the chat in the middle, "" for a new one
let isPrivate = false;
let count = 0;           // how many lines the open chat has
let writing = null;      // { id, el, text } while the open chat's reply comes in

document.body.classList.toggle("mac", isMac);
$("place").textContent = isMac ? "This Mac" : "This PC";

function escapeHtml(s) {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

// Enough markdown for a chat: headings, code, bold, italics, lists and paragraphs.
function render(src) {
  const blocks = [];
  const s = escapeHtml(src.replace(/\u0000/g, "").replace(/```[^\n]*\n?([\s\S]*?)(```|$)/g, (_m, code) => {
    blocks.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
    return `\n\n\u0000${blocks.length - 1}\u0000\n\n`;
  })).replace(/^(#{1,6} .*)$/gm, "\n\n$1\n\n")
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*\n]*)\*/g, "$1<em>$2</em>");
  const items = (rows, mark) => rows.map((r) => `<li>${r.replace(mark, "")}</li>`).join("");
  return s.split(/\n{2,}/).map((para) => {
    const text = para.trim(), rows = text.split("\n");
    if (!text) return "";
    if (/^\u0000\d+\u0000$/.test(text)) return blocks[+text.slice(1, -1)];
    if (/^#{1,6} /.test(text)) return `<h3>${text.replace(/^#+ /, "")}</h3>`;
    if (rows.every((r) => /^\s*[-*] /.test(r))) return `<ul>${items(rows, /^\s*[-*] /)}</ul>`;
    if (rows.every((r) => /^\s*\d+[.)] /.test(r))) return `<ol start="${parseInt(text, 10)}">${items(rows, /^\s*\d+[.)] /)}</ol>`;
    return `<p>${rows.join("<br>")}</p>`;
  }).join("");
}

function add(parent, tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text != null) el.textContent = text;
  parent.appendChild(el);
  return el;
}

// Keeps the newest line in view, unless the reader has scrolled up.
function keepingEnd(change) {
  const stick = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
  change();
  if (stick) scroller.scrollTop = scroller.scrollHeight;
}

function addLine({ who, text = "", steps = [], files = [], place, trouble }) {
  empty.hidden = true;
  const el = add(column, "div", `line ${who}`);
  if (who === "sunday") add(el, "div", "steps");
  const body = add(el, "div", "text");
  if (who === "you") body.textContent = text;
  else body.innerHTML = render(text);
  for (const s of steps) addStep(el, s);
  for (const f of files) addFile(f, place);
  if (trouble) add(el, "div", "trouble", TROUBLE[trouble] || TROUBLE.failed);
  return el;
}

function addStep(el, label) {
  add(el.querySelector(".steps"), "div", "step", label);
  $("steps").querySelector(".none")?.remove();
  add($("steps"), "div", "step", label).title = label;
}

// A file can be shown on the computer it was written on.
const PLACES = { mac: "the Mac", pc: "the PC", core: "the Core" };
function addFile(file, place = window.chat.place) {
  const list = $("files");
  if ([...list.children].some((c) => c.title === file)) return;
  list.querySelector(".none")?.remove();
  const row = add(list, "button", "file", file.split(/[\\/]/).pop());
  row.title = file;
  row.disabled = place !== window.chat.place;
  if (row.disabled) add(row, "small", "", `On ${PLACES[place] || "another device"}`);
  row.addEventListener("click", () => window.chat.reveal(openId, file));
}

function refresh() {
  go.innerHTML = writing ? STOP : SEND;
  go.setAttribute("aria-label", writing ? "Stop" : "Send");
  go.disabled = !writing && !input.value.trim();
  hint.textContent = writing ? "Esc to stop" : "";
  $("private").setAttribute("aria-pressed", String(isPrivate));
  $("kept").textContent = isPrivate ? "Private" : "Saved";
  $("title").textContent = chats.find((c) => c.id === openId)?.title || (isPrivate ? "New Private Chat" : "New Chat");
}

function greet() {
  const hour = new Date().getHours();
  empty.replaceChildren();
  add(empty, "div", "", isPrivate ? "Private Mode" : `Good ${hour < 5 ? "night" : hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"}, sir.`);
  if (isPrivate) add(empty, "small", "", "Kept here until you delete it, then gone for good.");
  empty.hidden = false;
}

function clear() {
  writing = null;
  count = 0;
  column.replaceChildren();
  for (const [id, none] of [["files", "None yet"], ["steps", "None yet"]]) {
    $(id).replaceChildren();
    add($(id), "div", "none", none);
  }
  greet();
}

function startOver(asPrivate = isPrivate) {
  window.chat.open("");
  openId = "";
  isPrivate = asPrivate;
  clear();
  refresh();
  drawChats();
  input.focus();
}

// `replyId` is the reply still being written in it, "" when there is none.
function show(chat, replyId) {
  openId = chat.id;
  isPrivate = !!chat.private;
  clear();
  count = chat.lines.length;
  const els = chat.lines.map(addLine);
  if (replyId) {
    writing = { id: replyId, el: els.at(-1), text: "", place: chat.lines.at(-1).place };
    writing.el.classList.add("writing");
  }
  scroller.scrollTop = scroller.scrollHeight;
  refresh();
  drawChats();
  input.focus();
}

function dayOf(time) {
  const start = new Date().setHours(0, 0, 0, 0);
  if (time >= start) return "Today";
  if (time >= start - 864e5) return "Yesterday";
  return time >= start - 6 * 864e5 ? "This Week" : "Earlier";
}

function drawChats() {
  const list = $("chats"), words = $("search").value.trim().toLowerCase();
  const shown = chats.filter((c) => c.private === isPrivate && c.title.toLowerCase().includes(words));
  let day = "";
  list.replaceChildren();
  if (!shown.length) add(list, "div", "none", words ? "No matches" : "No chats yet");
  for (const c of shown) {
    if (dayOf(c.updated) !== day) add(list, "h2", "", day = dayOf(c.updated));
    const row = add(list, "div", `chat${c.id === openId ? " open" : ""}`);
    const name = add(row, "button", "name", c.title);
    name.title = c.title;
    if (c.writing) add(row, "i", "dot ready writing").title = "Sunday is writing";
    name.addEventListener("click", () => { if (c.id !== openId) window.chat.open(c.id); });
    const drop = add(row, "button", "drop", "Delete");
    // The first press asks, the second deletes.
    drop.addEventListener("click", async () => {
      if (!drop.classList.contains("sure")) { drop.classList.add("sure"); drop.textContent = "Delete?"; return; }
      if (await window.chat.remove(c.id) && c.id === openId) startOver();
    });
    row.addEventListener("mouseleave", () => { drop.classList.remove("sure"); drop.textContent = "Delete"; });
  }
}

function grow() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 240)}px`;
  refresh();
}

function send() {
  const text = input.value.trim();
  if (!text || writing) return;
  input.value = "";
  count += 2;
  addLine({ who: "you", text });
  const el = addLine({ who: "sunday" });
  el.classList.add("writing");
  writing = { id: `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, el, text: "" };
  scroller.scrollTop = scroller.scrollHeight;
  grow();
  window.chat.send(writing.id, text, openId, isPrivate);
}

function finish(id, trouble) {
  if (writing?.id !== id) return;
  const { el, text } = writing;
  el.classList.remove("writing");
  if (trouble) keepingEnd(() => add(el, "div", "trouble", TROUBLE[trouble] || TROUBLE.failed));
  else if (!text && !el.querySelector(".step")) el.remove();
  if (trouble === "unsent") count -= 2;
  writing = null;
  refresh();
  input.focus();
}

// The panels remember being closed, and step aside on their own in a narrow window.
const closed = new Set(JSON.parse(localStorage.getItem("closed") || "[]"));
function fit() {
  for (const [name, width] of NARROW) document.body.classList.toggle(name, closed.has(name) || window.innerWidth < width);
}
function togglePanel(name) {
  if (document.body.classList.toggle(name)) closed.add(name);
  else closed.delete(name);
  localStorage.setItem("closed", JSON.stringify([...closed]));
}

window.chat.onOpened(show);
window.chat.onStarted((id, chatId) => { if (writing?.id === id) openId = chatId; });
window.chat.onToken((id, token) => {
  if (writing?.id !== id) return;
  writing.text += token;
  keepingEnd(() => { writing.el.querySelector(".text").innerHTML = render(writing.text); });
});
window.chat.onStep((id, label) => { if (writing?.id === id) keepingEnd(() => addStep(writing.el, label)); });
window.chat.onFile((id, file) => { if (writing?.id === id) addFile(file, writing.place); });
window.chat.onDone((id) => finish(id));
window.chat.onError((id, why) => finish(id, why));
window.chat.onList((list) => {
  const asked = chats.some((c) => c.id === openId);
  chats = list;
  refresh();
  drawChats();
  // The open chat went on, or was deleted, on another device.
  const open = chats.find((c) => c.id === openId);
  if (!open) { if (asked) startOver(); } else if (!writing && (open.writing || open.lines !== count)) window.chat.open(openId);
});
window.chat.onStatus((s) => {
  $("dot").className = `dot ${s}`;
  $("status").textContent = STATUS[s] || "";
});

input.addEventListener("input", grow);
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});
go.addEventListener("click", () => (writing ? window.chat.stop(writing.id) : send()));
$("new").addEventListener("click", () => startOver());
$("private").addEventListener("click", () => startOver(!isPrivate));
$("search").addEventListener("input", drawChats);
$("side-toggle").addEventListener("click", () => togglePanel("side-off"));
$("detail-toggle").addEventListener("click", () => togglePanel("detail-off"));
window.addEventListener("resize", fit);
document.addEventListener("keydown", (e) => {
  const key = e.key.toLowerCase(), mod = e.metaKey || e.ctrlKey;
  if (e.key === "Escape" && writing) { e.preventDefault(); window.chat.stop(writing.id); }
  if (mod && key === "n") { e.preventDefault(); startOver(); }
  if (mod && key === "w" && !isMac) { e.preventDefault(); window.chat.close(); }
});

fit();
clear();
refresh();
drawChats();
input.focus();
