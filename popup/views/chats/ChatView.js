// Sunday's chat window: one conversation, written to and answered in text.
// Private Mode starts a conversation that is saved nowhere; switching it either way starts over.
// Enter sends, Shift+Enter starts a new line, Escape stops a reply, and Cmd/Ctrl+N starts over.

const lines = document.getElementById("lines");
const empty = document.getElementById("empty");
const input = document.getElementById("input");
const go = document.getElementById("go");
const dot = document.getElementById("dot");
const hint = document.getElementById("hint");
const lock = document.getElementById("private");
const mod = window.chat.platform === "darwin" ? "⌘" : "Ctrl+";

const SEND = '<svg viewBox="0 0 14 14"><path d="M7 12V2M2.5 6.5 7 2l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const STOP = '<svg viewBox="0 0 14 14"><rect x="3" y="3" width="8" height="8" rx="1.5" fill="currentColor"/></svg>';
const TROUBLE = {
  unreachable: "Sunday is out of reach right now. The computer she runs on may be asleep or off.",
  failed: "Something went wrong with that one. Try it again.",
};

let fresh = true;        // the next message starts a new conversation
let said = false;        // anything has been said in this conversation
let isPrivate = false;   // this conversation is kept nowhere but this window
let writing = null;      // { id, el, text } while a reply comes in

function escapeHtml(s) {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

// Enough markdown for a chat: code blocks, inline code, bold, italics, lists and paragraphs.
function render(src) {
  const blocks = [];
  let s = src.replace(/```[^\n]*\n?([\s\S]*?)(```|$)/g, (_m, code) => {
    blocks.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
    return `\u0000${blocks.length - 1}\u0000`;
  });
  s = escapeHtml(s)
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  const out = [];
  for (const para of s.split(/\n{2,}/)) {
    const rows = para.split("\n");
    if (/^\u0000\d+\u0000$/.test(para.trim())) out.push(para.trim());
    else if (rows.every((r) => /^\s*[-*]\s+/.test(r))) out.push(`<ul>${rows.map((r) => `<li>${r.replace(/^\s*[-*]\s+/, "")}</li>`).join("")}</ul>`);
    else if (rows.every((r) => /^\s*\d+[.)]\s+/.test(r))) out.push(`<ol>${rows.map((r) => `<li>${r.replace(/^\s*\d+[.)]\s+/, "")}</li>`).join("")}</ol>`);
    else if (para.trim()) out.push(`<p>${rows.join("<br>")}</p>`);
  }
  return out.join("").replace(/\u0000(\d+)\u0000/g, (_m, i) => blocks[i]);
}

function nearBottom() { return lines.scrollHeight - lines.scrollTop - lines.clientHeight < 80; }

function addLine(who, text) {
  empty.hidden = true;
  const el = document.createElement("div");
  el.className = `line ${who}`;
  el.innerHTML = `<div class="who">${who === "you" ? "You" : "Sunday"}</div><div class="text"></div>`;
  el.querySelector(".text").innerHTML = render(text);
  lines.appendChild(el);
  lines.scrollTop = lines.scrollHeight;
  return el;
}

function refresh() {
  go.innerHTML = writing ? STOP : SEND;
  go.setAttribute("aria-label", writing ? "Stop" : "Send");
  go.disabled = !writing && !input.value.trim();
  hint.textContent = writing ? "Esc to stop" : said ? `${mod}N for a new conversation` : "";
}

function grow() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 200) + "px";
  refresh();
}

function send() {
  const text = input.value.trim();
  if (!text || writing) return;
  input.value = "";
  grow();
  addLine("you", text);
  said = true;
  const id = Date.now().toString(36);
  const el = addLine("sunday", "");
  el.classList.add("writing");
  writing = { id, el, text: "", steps: 0 };
  refresh();
  window.chat.send(id, text, fresh, isPrivate);
  fresh = false;
}

function finish(id, trouble) {
  if (!writing || writing.id !== id) return;
  const { el, text } = writing;
  el.classList.remove("writing");
  if (!text && !writing.steps) el.remove();
  if (trouble) addLine("sunday", TROUBLE[trouble] || TROUBLE.failed).classList.add("trouble");
  writing = null;
  refresh();
  input.focus();
}

function startOver() {
  window.chat.reset();
  writing = null;
  fresh = true;
  said = false;
  lines.querySelectorAll(".line").forEach((el) => el.remove());
  empty.hidden = false;
  refresh();
  input.focus();
}

window.chat.onToken((id, token) => {
  if (!writing || writing.id !== id) return;
  const stick = nearBottom();
  writing.text += token;
  writing.el.querySelector(".text").innerHTML = render(writing.text);
  if (stick) lines.scrollTop = lines.scrollHeight;
});
window.chat.onStep((id, label) => {
  if (!writing || writing.id !== id) return;
  const stick = nearBottom();
  let steps = writing.el.querySelector(".steps");
  if (!steps) {
    steps = document.createElement("div");
    steps.className = "steps";
    writing.el.insertBefore(steps, writing.el.querySelector(".text"));
  }
  const row = document.createElement("div");
  row.className = "step";
  row.textContent = label;
  steps.appendChild(row);
  writing.steps++;
  if (stick) lines.scrollTop = lines.scrollHeight;
});
window.chat.onDone((id) => finish(id));
window.chat.onError((id, why) => finish(id, why));
window.chat.onStatus((s) => {
  dot.className = `dot ${s}`;
  dot.title = { ready: "Ready", waking: "Waking up", unreachable: "Out of reach" }[s] || "";
});

input.addEventListener("input", grow);
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});
lock.addEventListener("click", () => {
  isPrivate = !isPrivate;
  lock.setAttribute("aria-pressed", String(isPrivate));
  empty.textContent = isPrivate ? "Private Mode. This conversation isn\u2019t saved." : "Write to Sunday.";
  startOver();
});
go.addEventListener("click", () => (writing ? window.chat.stop() : send()));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && writing) { e.preventDefault(); window.chat.stop(); }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "n") { e.preventDefault(); startOver(); }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "w" && window.chat.platform !== "darwin") { e.preventDefault(); window.chat.close(); }
});
refresh();
input.focus();
