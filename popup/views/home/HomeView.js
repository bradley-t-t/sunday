"use strict";
// The popup's Home: what Sunday is doing now.

// Everything Sunday has going this second, across every computer, the Core, the routines and the
// truck: what waits on the user first, then the rest newest first. Each shows the step it's on, from
// the Core's live list, with the controls that act on it. With nothing going, Home is all but
// empty: a Ready pill, how to ask, and the next two things Sunday starts on its own.
const TRUCK_LIVE_MS = 15 * 60000;
let homeTimer = null;

function loadHome() {
  clearTimeout(homeTimer);
  if (!(tab === "home" && !page && shown.visible)) return;
  loadJobs();
  loadRoutines();
  loadTruck();
  homeTimer = setTimeout(loadHome, 30000);
}

function liveItems() {
  const out = [];
  for (const c of chats) {
    if (c.status === "waiting") out.push({ kind: "wait", c, at: c.since || c.at || 0 });
    else if (c.status === "working") out.push({ kind: "chat", c, at: c.since || c.at || 0 });
  }
  for (const r of routines ? allRoutines() : []) {
    if (r.result === "running") out.push({ kind: "routine", r, at: msOf(r.last) || 0 });
  }
  const t = truck?.truck, tAt = toMs(t?.at);
  if (t?.ignition_on && tAt && Date.now() - tAt < TRUCK_LIVE_MS) out.push({ kind: "truck", t, at: tAt });
  return out.sort((a, b) => (a.kind === "wait" ? 0 : 1) - (b.kind === "wait" ? 0 : 1) || b.at - a.at);
}

function liveLine() {
  if (!connected) return statusLine();
  if (muted) return "Microphone off";
  const items = liveItems();
  const waiting = items.filter((i) => i.kind === "wait").length;
  if (!items.length) return "Nothing going";
  return [plural(items.length, "thing going", "things going"), waiting ? `${waiting} ${waiting === 1 ? "needs" : "need"} you` : ""]
    .filter(Boolean).join(" · ");
}

function liveButton(label, glyph, onClick, ink) {
  const b = button(`pillbtn small${ink ? " ink" : ""}`);
  if (glyph) b.append(iconEl("span", "glyph-xs", glyph));
  b.append(document.createTextNode(label));
  b.addEventListener("click", (e) => { e.stopPropagation(); onClick(b); });
  return b;
}

// Stop asks once more before it stops anything: the first click arms it for four seconds.
function armed(b) {
  if (b.dataset.sure === "1") return true;
  b.dataset.sure = "1";
  b.lastChild.textContent = "Stop it?";
  b.classList.add("ink");
  setTimeout(() => { b.dataset.sure = ""; b.lastChild.textContent = "Stop"; b.classList.remove("ink"); }, 4000);
  return false;
}

function stopJob(b, id) {
  if (!armed(b)) return;
  b.disabled = true;
  pi("jobStop", { id }).then((r) => {
    if (!r.ok || r.data?.ok === false) console.warn("stopping an operation failed", r.data?.reason || r.error);
    return loadJobs();
  }).catch((e) => console.error("stopping an operation failed", e));
}

function liveRow(it) {
  const row = el("div", `live-item${it.kind === "wait" ? " waits" : ""}`);
  const top = el("div", "live-top");
  // The same status dot as Conversations and Routines, with its word leading the line under it.
  const dot = el("span", `cdot ${it.kind === "wait" ? "waiting" : "working"}`);
  dot.setAttribute("aria-hidden", "true");
  let title = "", line = "", since = it.at, acts = [];
  const word = it.kind === "wait" ? CHAT_WORDS.waiting : it.kind === "chat" ? CHAT_WORDS.working : ROUTINE_WORDS.running;
  if (it.kind === "wait" || it.kind === "chat") {
    const c = it.c;
    title = c.title;
    line = c.doing || (it.kind === "wait" ? c.said : c.summary) || "";
    if (c.id.startsWith("job-")) acts.push(liveButton("Stop", "stop", (b) => stopJob(b, c.id.slice(4))));
    if (canOpen(c)) acts.push(liveButton("Open", "open", () => openConvo(c), it.kind === "wait"));
    else acts.push(liveButton("Details", null, () => { showTab("conversations"); openConvoDetail(c.id); }));
  } else if (it.kind === "routine") {
    title = it.r.name;
    line = it.r.summary || "";
    acts.push(liveButton("Details", null, () => { showTab("routines"); openRoutineDetail(it.r.id); }));
  } else {
    title = "Truck";
    line = truckWords(it.t).facts || "";
    acts.push(liveButton("Controls", null, () => showTab("truck")));
  }
  const time = el("span", "live-time");
  if (since) { time.dataset.started = since; time.dataset.ended = 0; time.textContent = lasted(Date.now() - since); }
  top.append(dot, el("b", "live-title", title), time);
  const said = el("div", it.kind === "wait" ? "live-ask" : "live-step");
  said.append(el("b", null, word), document.createTextNode(line ? ` · ${line}` : ""));
  row.append(top, said);
  if (acts.length) { const a = el("div", "live-acts"); a.append(...acts); row.append(a); }
  row.title = title;
  return row;
}

const clock = (ms) => {
  const d = new Date(ms), t = new Date();
  const time = timeOf(ms);
  return d.toDateString() === t.toDateString() ? time
    : d.toDateString() === new Date(t.getTime() + DAY_MS).toDateString() ? `Tomorrow ${time}`
    : `${d.toLocaleDateString([], { weekday: "short" })} ${time}`;
};

// The centered block on Home: "All quiet" with nothing going, or why Sunday can't hear the user
// right now, with the one thing to do about it.
const QUIET_TITLES = { idle: "All quiet", muted: "The microphone is off", offline: "Out of reach" };

function quietAct(kind) {
  if (kind === "offline") {
    const wait = el("span", "quiet-wait");
    wait.innerHTML = SPINNER;
    return [wait];
  }
  if (kind !== "muted") return [];
  const b = button("pillbtn ink");
  b.innerHTML = icon("mic", "sm");
  b.append(document.createTextNode("Turn it on"));
  b.addEventListener("click", () => send({ type: "unmute" }));
  return [b];
}

function renderLive() {
  const items = liveItems();
  const kind = liveState(ANSWER_LINGER_MS).kind;
  const next = (routines ? allRoutines() : []).filter((r) => r.next && msOf(r.next) > Date.now() && r.enabled !== false)
    .sort((a, b) => msOf(a.next) - msOf(b.next)).slice(0, 2);
  const key = JSON.stringify([items.map((i) => [i.kind, i.c?.id || i.r?.id || "truck", i.c?.status, i.c?.doing, i.c?.said, i.c?.title, i.r?.summary, i.t?.at]),
    kind, connected, next.map((r) => [r.id, r.next])]);
  const box = $("aLive");
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren(...items.map(liveRow));
  const allQuiet = connected && !items.length && kind === "idle";
  const shown = kind in QUIET_TITLES ? kind : "idle";
  $("aQuiet").hidden = !allQuiet && shown === "idle";
  const view = describe({ kind: shown });
  setPill($("aQuietPill"), view);
  setText($("aQuietTitle"), QUIET_TITLES[shown]);
  setText($("aQuietSaid"), view.said);
  $("aQuietAct").replaceChildren(...quietAct(shown));
  $("aNextBlock").hidden = !allQuiet || !next.length;
  $("aNext").replaceChildren(...next.map((r) => {
    const b = button("row");
    b.append(el("span", "what", r.name), el("span", "sub2", clock(msOf(r.next))));
    b.addEventListener("click", () => { showTab("routines"); openRoutineDetail(r.id); });
    return b;
  }));
}
