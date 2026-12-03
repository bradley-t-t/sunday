"use strict";
// The popup's Conversations page.

// Every conversation the user has had, everywhere, in one list: the live ones from the Core's list, the
// last month of past sessions from every machine (the Core reads them on demand), and the chats
// kept on claude.ai, read by this app with the user's own sign-in. The one picked opens over the list:
// where it stands, the whole conversation, and the way back into it.
const DAY_MS = 86400000;
let convoPast = null, convoPastAt = 0, convoPastError = "";
let webChats = null, webState = "unknown", webError = "";   // unknown | connected | signin | error
let convoPick = null, convoQuery = "", convoShown = 120;
let convoTimer = null, convoLoading = false;
const convoExtra = new Map();      // chat id -> { asked, said, turns, log } fetched for the detail
const convoLogs = new Map();       // chat id -> { log, at, loading } read off the machine it's on
const STATE_WORDS = { ...CHAT_WORDS, closed: "Closed" };

async function loadConvos(force) {
  clearTimeout(convoTimer);
  if (convoLoading) return;
  convoLoading = true;
  const [past, web] = await Promise.all([
    !force && convoPast && Date.now() - convoPastAt < 60000 ? null : pi("history"),
    api.webChats ? api.webChats().catch((e) => { console.error("reading the claude.ai chats failed", e); return null; }) : null,
  ]).finally(() => { convoLoading = false; });
  if (past) {
    if (past.ok && Array.isArray(past.data?.past)) { convoPast = past.data.past; convoPastError = ""; convoPastAt = Date.now(); }
    else convoPastError = past.error || "The past conversations didn’t answer.";
  }
  if (web) {
    if (web.ok) { webChats = web.chats || []; webState = "connected"; webError = ""; }
    else { webState = web.signin ? "signin" : "error"; webError = web.error || ""; if (web.signin) webChats = null; }
  }
  renderConvos(true);
  if (tab === "conversations" && !page && shown.visible) convoTimer = setTimeout(() => loadConvos(), 60000);
}

// One list, the most recent first, wherever each one is.
function allConvos() {
  const out = [], ids = new Set();
  for (const c of chats) { ids.add(c.id); out.push({ ...c, live: true }); }
  for (const c of convoPast || []) if (!ids.has(c.id)) { ids.add(c.id); out.push(c); }
  for (const c of webChats || []) {
    if (ids.has(c.id)) continue;
    ids.add(c.id);
    out.push({ ...c, status: Date.now() - c.at < DAY_MS ? "idle" : "closed", on: "web" });
  }
  return out.sort((a, b) => (b.at || 0) - (a.at || 0));
}

// Every word of a search is somewhere in the text. An empty search finds everything.
function hasWords(text, q) {
  if (!q) return true;
  const hay = text.toLowerCase();
  return q.split(/\s+/).every((w) => hay.includes(w));
}

function matches(c, q) {
  return hasWords(`${c.title} ${c.summary || ""} ${c.project || ""} ${c.asked || ""} ${c.said || ""}`, q);
}

// Where a conversation falls in the list: by day, then by month.
function bucket(c, now) {
  const d = new Date(c.at || 0), t = new Date(now);
  const start = new Date(t.getFullYear(), t.getMonth(), t.getDate()).getTime();
  if (c.at >= start) return "Today";
  if (c.at >= start - DAY_MS) return "Yesterday";
  if (c.at >= start - 6 * DAY_MS) return "Earlier this week";
  if (d.getFullYear() === t.getFullYear()) return d.toLocaleDateString(undefined, { month: "long" });
  return d.toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

// A time as short as a list can hold it: 4m, 2h, Tue, Nov 4.
function shortWhen(ms) {
  if (!ms) return "";
  const s = (Date.now() - ms) / 1000;
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  const d = new Date(ms);
  if (s < 6 * 86400) return d.toLocaleDateString(undefined, { weekday: "short" });
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function longWhen(ms) {
  if (!ms) return "";
  const d = new Date(ms);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleString(undefined, { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }), hour: "numeric", minute: "2-digit" });
}

function convoRow(c) {
  const line = c.summary || c.asked || c.said || "";
  let sub = null;
  // While searching, the bold lead is the state; otherwise it's the project.
  const lead = convoQuery.trim() ? STATE_WORDS[c.status] : c.project;
  if (lead || line) {
    sub = el("span", "c-sub");
    if (lead) sub.append(el("b", null, lead), document.createTextNode(line ? ` · ${line}` : ""));
    else sub.textContent = line;
  }
  return listRow({ id: c.id, picked: convoPick === c.id, dot: c.status, title: c.title, time: shortWhen(c.at), sub,
    onOpen: () => openConvoDetail(c.id) });
}

function scrollToRow(list, id) {
  $(list).querySelector(`.c-row[data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest" });
}

function showDetail(detail, render) {
  placePage();
  render(true);
  $(detail).scrollTop = 0;
}

function pickConvo(id, scroll) {
  convoPick = id;
  renderConvos(true);
  if (scroll) scrollToRow("cList", id);
}

// A conversation picked in the list opens over it, with the way back in the header.
function openConvoDetail(id) {
  convoPick = id;
  convoOpen = true;
  showDetail("cDetail", renderConvos);
}

// It can be opened where it lives: the Claude app on this computer, for its own sessions and for
// the chats.
const canOpen = (c) => !!c.link && (c.on === "desk" || c.on === "web");
function openConvo(c) { if (canOpen(c)) api.openLink(c.link); }

function renderConvos(force) {
  if (!$("cList")) return;
  const now = Date.now();
  const every = allConvos();
  const q = convoQuery.trim().toLowerCase();
  // The clear button shows in place of the "/" key while there's a search.
  const clear = document.getElementById("cClear");
  if (clear) {
    clear.hidden = !q;
    const kbd = $("cSearch").parentElement.querySelector("kbd");
    if (kbd) kbd.hidden = !!q;
  }
  const shownList = every.filter((c) => matches(c, q));
  const key = JSON.stringify([shownList.map((c) => [c.id, c.status, c.title, c.at, c.summary]), convoPick, q,
    convoShown, webState, connected, !!convoPast, convoPastError, Math.floor(now / 60000)]);
  const list = $("cList");
  if (!force && list.dataset.key === key) return;
  list.dataset.key = key;

  // The list, newest first, grouped by day and month.
  // While searching, one heading says how many matched in place of the day groups.
  const out = q
    ? (shownList.length ? [el("div", "cl-group", plural(shownList.length, "conversation", "conversations")), ...shownList.slice(0, convoShown).map(convoRow)] : [])
    : groupedRows(shownList.slice(0, convoShown), (c) => bucket(c, now), convoRow);
  if (shownList.length > convoShown) {
    const more = button("cl-more", `Show ${Math.min(120, shownList.length - convoShown)} more`);
    more.addEventListener("click", () => { convoShown += 120; renderConvos(true); });
    out.push(more);
  }
  if (!out.length) {
    const why = !connected && !convoPast ? "The conversations come back with the Core."
      : q ? `Nothing matches “${convoQuery.trim()}”.`
      : convoPast == null && !convoPastError ? "Gathering every conversation…" : "No conversations yet.";
    out.push(el("div", "cl-empty", why));
  }
  const scrollTop = list.scrollTop;
  list.replaceChildren(...out);
  list.scrollTop = scrollTop;

  // The foot: the chats' sign-in while there isn't one, and a note when something couldn't be read.
  // There's no foot while searching, nor when everything was read.
  const foot = $("cFoot");
  const failed = convoPastError || webState === "error";
  foot.hidden = !!q || (webState === "connected" && !failed);
  if (webState === "signin" || webState === "unknown") {
    signInFoot(foot, "Bring in the rest", "Sign in once and every conversation joins this list.",
      webState === "unknown", () => loadConvos(true));
  } else if (failed) {
    countFoot(foot, `${plural(every.length, "conversation", "conversations")}.`,
      convoPastError || webError || "Some couldn’t be read.", () => loadConvos(true));
  }

  renderConvoDetail(every.find((c) => c.id === convoPick) || null);
}

function renderConvoDetail(c) {
  const box = $("cDetail");
  const extra = c && convoExtra.get(c.id);
  // A Code session's whole conversation is read off its machine when it's picked, and again
  // whenever it has moved on since.
  if (c && ["core", "desk", "pc"].includes(c.on) && !String(c.id).startsWith("job-")) {
    const had = convoLogs.get(c.id);
    if (!had || (!had.loading && (c.at || 0) > had.at && Date.now() - had.read > 8000)) {
      const at = c.at || 0;
      convoLogs.set(c.id, { ...(had || {}), loading: true, at, read: Date.now() });
      pi("chatLog", { id: c.id, on: c.on }).then((r) => {
        const log = r?.ok && Array.isArray(r.data?.log) ? r.data.log : had?.log;
        convoLogs.set(c.id, { log, at, read: Date.now(), failed: !log });
        if (convoPick === c.id) renderConvos(true);
      }).catch((e) => console.error("showing a conversation failed", e));
    }
  }
  const logOf = convoLogs.get(c?.id);
  const key = JSON.stringify([c && [c.id, c.status, c.title, c.summary, c.asked, c.said, c.at, c.turns], extra, logOf?.log?.length, logOf?.log?.at(-1)?.text?.length, logOf?.loading, Math.floor(Date.now() / 60000)]);
  if (box.dataset.key === key) return;
  const sameChat = box.dataset.id === String(c?.id);
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  const keepAt = box.scrollTop;
  box.dataset.key = key;
  box.dataset.id = String(c?.id);
  if (!c) { emptyDetail(box, "chat", "Pick a conversation", "Its state, where it stands and the whole conversation show here."); return; }
  // A web chat is read when it's first picked.
  if (c.on === "web" && !extra && c.org && c.uuid && api.webChat) {
    convoExtra.set(c.id, { loading: true });
    api.webChat(c.org, c.uuid)
      .catch((e) => { console.error("reading a claude.ai chat failed", e); return null; })
      .then((r) => { convoExtra.set(c.id, r?.ok ? r : { failed: true }); renderConvoDetail(c); })
      .catch((e) => console.error("showing a claude.ai chat failed", e));
  }
  const asked = c.asked || extra?.asked || "", said = c.said || extra?.said || "";
  const turns = c.turns || extra?.turns || 0;

  const inner = el("div", "cd-inner");
  const top = el("div", "cd-top");
  top.append(statePill(c.status, STATE_WORDS[c.status] || "At rest"));
  if (c.project) top.append(el("span", "meta", c.project));
  top.append(el("span", "sp"));
  if (canOpen(c)) {
    const open = button("pillbtn ink", "Open");
    open.title = "Open it";
    open.addEventListener("click", () => openConvo(c));
    top.append(open);
  }
  inner.append(top, el("h2", "cd-title", c.title));

  const facts = el("div", "cd-facts");
  if (c.created) facts.append(fact("Started", longWhen(c.created)));
  if (c.at) facts.append(fact("Last active", ago(c.at)));
  if (turns) facts.append(fact("Turns", String(turns)));
  if (facts.childElementCount) inner.append(facts);

  if (c.summary) {
    inner.append(section("Where it stands", stands(c.status === "error" ? "alert" : c.status === "waiting" ? "chat" : "check", c.summary)));
  }

  const ex = el("div", "cd-exchange");
  const whole = (c.on === "web" ? extra?.log : logOf?.log) || [];
  if (whole.length) {
    for (const m of whole) ex.append(el("div", `bubble ${m.who === "you" ? "you" : "them"} whole`, m.text));
  } else if ((c.on === "web" ? extra?.loading : logOf?.loading) && !asked && !said) {
    ex.append(el("div", "cd-loading", "Reading it…"));
  } else {
    if (asked) ex.append(el("div", "bubble you whole", asked));
    if (said) ex.append(el("div", "bubble them whole", said));
    if (logOf?.loading) ex.append(el("div", "cd-loading", "Reading the rest…"));
    else if (!asked && !said) ex.append(el("div", "cd-loading", (extra?.failed || logOf?.failed) ? "It couldn’t be read just now." : "Nothing to show from it."));
  }
  inner.append(section("Conversation", ex));
  box.replaceChildren(inner);
  // A new pick opens at the latest message; a refresh keeps the user's place unless it was at the end.
  box.scrollTop = !sameChat || atEnd ? box.scrollHeight : keepAt;
}

$("cSearchGlyph").innerHTML = icon("search");
$("cSearch").addEventListener("input", (e) => { convoQuery = e.target.value; convoShown = 120; renderConvos(true); });
document.getElementById("cClear")?.addEventListener("click", () => {
  convoQuery = "";
  $("cSearch").value = "";
  convoShown = 120;
  renderConvos(true);
  $("cSearch").focus();
});
listKeys("conversations", $("cSearch"), $("cList"), {
  query: () => convoQuery,
  clear: () => { convoQuery = ""; renderConvos(true); },
  isOpen: () => convoOpen,
  picked: () => convoPick,
  pick: (id) => pickConvo(id, true),
  enter: () => {
    const c = allConvos().find((x) => x.id === convoPick);
    if (!c) return false;
    if (convoOpen) openConvo(c);
    else openConvoDetail(c.id);
    return true;
  },
});
setInterval(() => { if (shown.visible && tab === "conversations") renderConvos(); }, 30000);
