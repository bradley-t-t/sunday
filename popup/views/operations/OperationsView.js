"use strict";
// What Sunday does on its own and for the owner: its rhythm, its operations and the truck.

// What Sunday looks into on its own between exchanges (RhythmService.py on the Pi): its mood heads the
// popup when nothing else needs saying, and Settings shows where its attention goes.
let mind = null;
const ATTENTION = { conversations: "Conversations", sky: "The sky", day: "The day ahead", truck: "The truck",
  sites: "The sites", mail: "The mail", operations: "Operations", self: "Itself" };

function setMind(m) {
  mind = m && typeof m === "object" ? m : null;
  dirty();
}

function tickWork() {
  for (const s of document.querySelectorAll("[data-started]")) {
    s.textContent = Number(s.dataset.ended) ? "Done" : lasted(Date.now() - Number(s.dataset.started));
  }
}
setInterval(tickWork, 1000);

// Sunday's words in the chat are Markdown: lists, bold, italics and code are drawn, never raw HTML
// or images, and a link is shown as text.
const chatMd = window.markdownit ? window.markdownit({ html: false, linkify: false, breaks: true }) : null;
if (chatMd) {
  chatMd.disable(["image"]);
  chatMd.renderer.rules.link_open = () => "<span>";
  chatMd.renderer.rules.link_close = () => "</span>";
}
function markdownBubble(text, cls) {
  const b = el("div", cls);
  if (!chatMd || !window.DOMPurify) { b.textContent = text; return b; }
  b.classList.add("md");
  b.innerHTML = window.DOMPurify.sanitize(chatMd.render(String(text)), {
    ALLOWED_TAGS: ["p", "br", "strong", "b", "em", "i", "code", "pre", "ul", "ol", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "span", "del", "s", "hr"],
    ALLOWED_ATTR: [],
  });
  return b;
}

// The whole dialogue since Sunday opened on this computer, the user's words on the right.
let threadSize = 0;
function renderThread() {
  const list = [...cards.values()].filter((c) => (c.heard && c.you) || (c.reply && !c.filler) || c.state === "thinking")
    .sort((a, b) => a.at - b.at);
  const key = list.map((c) => `${c.id}:${c.heard}:${c.you}:${c.reply}:${c.state}:${c.filler}:${c.finished}:${c.status}`).join("|");
  const thread = $("thread");
  if (thread.dataset.key === key) return;
  thread.dataset.key = key;
  const nearEnd = isNearEnd();
  const out = [];
  let day = "", bubbles = 0;
  for (const c of list) {
    const d = new Date(c.at).toDateString();
    if (d !== day) { day = d; out.push(el("div", "day", dayOf(c.at))); }
    if (c.heard && c.you) {
      out.push(el("div", "bubble you", c.you));
      bubbles++;
      out.push(el("div", "bubble-meta you", (c.ear ? "Heard here · " : "") + timeOf(c.at)));
    }
    const replied = c.reply && !c.filler;
    if (!replied && !c.finished) {
      // Sunday is still working on it: a spinner and what it's doing, not a bubble.
      const s = el("div", "thread-status");
      s.innerHTML = SPINNER;
      s.append(el("span", null, c.status || "Thinking"));
      out.push(s);
      continue;
    }
    const answer = replied ? c.reply : c.note || "";
    if (answer) {
      const cls = `bubble them${!c.reply || c.filler ? " quiet" : ""}`;
      out.push(c.reply && !c.filler ? markdownBubble(answer, cls) : el("div", cls, answer));
      bubbles++;
      const label = c.kind === "announce" ? "Announcement" : c.kind === "late" ? "Follow-up" : c.state === "error" ? "Couldn’t answer" : "";
      out.push(el("div", "bubble-meta", [label, c.doneAt ? timeOf(c.doneAt) : ""].filter(Boolean).join(" · ")));
    }
  }
  if (!out.length) {
    const empty = el("div", "empty");
    const m = el("div", "empty-mark");
    m.innerHTML = SUN;
    const asks = el("div", "empty-asks");
    for (const q of ["What’s on my calendar today?", "Is the truck locked?", "What needs me right now?"]) {
      const b = button("pillbtn", q);
      b.addEventListener("click", () => { $("aAskText").value = q; $("aAsk").requestSubmit(); });
      asks.append(b);
    }
    empty.append(m, el("div", "empty-title", "Nothing said yet"), asks);
    out.push(empty);
  }
  threadSize = bubbles;
  thread.replaceChildren(...out);
  if (nearEnd) scrollThread();
}

function isNearEnd() {
  const s = $("homeScroll");
  return s.scrollHeight - s.scrollTop - s.clientHeight < 120;
}

function scrollThread(now) {
  const s = $("homeScroll");
  requestAnimationFrame(() => s.scrollTo({ top: s.scrollHeight, behavior: now ? "auto" : "smooth" }));
}

let jobs = null, jobsError = "", jobsAt = 0, jobsTimer = null;
const underway = (j) => j.status === "running" || j.status === "queued";
const activeJobs = () => (jobs?.jobs || []).filter(underway).length;
function jobsLine() {
  if (!jobs) return "Operations";
  const n = activeJobs();
  return n ? `${plural(n, "operation", "operations")} underway` : "Nothing underway";
}

async function loadJobs() {
  clearTimeout(jobsTimer);
  const r = await pi("jobs");
  if (r.ok && r.data && Array.isArray(r.data.jobs)) { jobs = r.data; jobsError = ""; }
  else jobsError = r.error || r.data?.reason || "The operations didn’t answer.";
  jobsAt = Date.now();
  renderJobs();
  dirty();
  if (tab === "activity" && !page && shown.visible) jobsTimer = setTimeout(loadJobs, JOBS_EVERY_MS);
}

function group(title, children, extra) {
  const g = document.createDocumentFragment();
  const head = el("div", "group-title");
  head.append(el("span", null, title));
  if (extra) head.append(extra);
  const card = el("div", "card");
  card.append(...children);
  g.append(head, card);
  return g;
}

function item({ lead, leadInk, title, text, clip, side, actions, track }) {
  const row = el("div", "item");
  const l = iconEl("span", `lead${leadInk ? " ink" : ""}`, lead);
  const body = el("div", "body");
  body.append(el("div", "title", title));
  if (text) body.append(el("div", `text${clip ? " clip" : ""}`, text));
  if (track) body.append(el("div", "track"));
  row.append(l, body);
  // The time and the row's buttons share one column at the right, the time level with the title
  // and the buttons under it, so the title and its track keep the row's width.
  const aside = side && actions ? el("div", "aside") : row;
  if (side) {
    const s = el("span", "side-text", side.text || "");
    if (side.started) { s.dataset.started = side.started; s.dataset.ended = 0; }
    aside.append(s);
  }
  if (actions) { const a = el("div", "actions"); a.append(...actions); aside.append(a); }
  if (aside !== row) row.append(aside);
  return row;
}

function renderLiveTasks(running) {
  const box = $("actLive");
  const key = running.map((t) => `${t.id}:${t.label}:${t.status}`).join("|");
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren();
  if (!running.length) return;
  box.append(group("In progress", running.map((t) => item({
    lead: "activity", leadInk: true, title: t.label, text: t.status && t.status !== t.label ? t.status : "", track: true,
    side: { started: t.started },
  }))));
}

// Operations the owner asked to stop that are still underway: they read "Stopping…" until they end.
const stoppingJobs = new Set();

function renderJobs() {
  const live = $("actJobs"), done = $("actDone");
  live.replaceChildren();
  done.replaceChildren();
  if (!jobs) {
    live.append(group("Operations", [el("div", "note-line", jobsError || "Loading…")]));
    return;
  }
  const list = jobs.jobs || [];
  const going = list.filter(underway);
  for (const id of stoppingJobs) if (!going.some((j) => j.id === id)) stoppingJobs.delete(id);
  const finished = list.filter((j) => !underway(j))
    .sort((a, b) => (toMs(b.ended) || 0) - (toMs(a.ended) || 0));
  const refresh = button("link", jobsError ? "Try again" : `Updated ${ago(jobsAt)}`);
  refresh.addEventListener("click", loadJobs);
  if (!going.length && !runningTasks().length) {
    const empty = el("div", "empty");
    empty.append(iconEl("div", "empty-mark", "activity"), el("div", "empty-title", "Nothing underway"),
      el("div", "empty-text", "Work Sunday does on this computer shows here while it runs."), refresh);
    live.append(empty);
  } else live.append(group("Operations", going.length ? going.map((j) => {
    const stop = button("pillbtn", "Stop");
    stop.addEventListener("click", async () => {
      if (!armed(stop)) return;
      stop.disabled = true;
      stoppingJobs.add(j.id);
      const r = await pi("jobStop", { id: j.id });
      if (!r.ok || r.data?.ok === false) { stoppingJobs.delete(j.id); jobsError = r.data?.reason || r.error || "Sunday couldn’t stop that operation."; }
      loadJobs();
    });
    const started = toMs(j.started) || toMs(j.created);
    const stopping = stoppingJobs.has(j.id);
    const spin = el("span");
    if (stopping) spin.innerHTML = SPINNER;
    return item({
      lead: j.status === "running" ? "activity" : "clock", leadInk: j.status === "running",
      title: j.label || j.asked || "An operation",
      text: stopping ? "Stopping…" : [j.status === "queued" ? "Waiting" : "Running", j.where === "mac" ? "on this computer" : "in the Core"].join(" ") + (j.asked && j.asked !== j.label ? ` · “${j.asked}”` : ""),
      track: j.status === "running", side: started ? { started } : null, actions: [stopping ? spin : stop],
    });
  }) : [el("div", "note-line", "Nothing underway.")], refresh));
  if (jobsError && jobs) live.append(el("div", "note-line", jobsError));
  if (finished.length) {
    done.append(group("Finished", finished.slice(0, 12).map((j) => item({
      lead: j.status === "done" ? "check" : j.status === "stopped" ? "stop" : "alert",
      title: j.label || j.asked || "An operation",
      text: j.error || j.result || (j.status === "stopped" ? "Stopped." : ""), clip: true,
      side: { text: toMs(j.ended) ? ago(toMs(j.ended)) : "" },
    }))));
  }
}

let truck = null, truckError = false, truckAt = 0, truckBusy = null, routine = null, routineError = "";
const TRUCK_ACTIONS = [
  ["start", "Start", "engine", "Start the truck now?"],
  ["stop", "Stop", "stop", "Turn the truck off?"],
  ["lock", "Lock", "lock", ""],
  ["unlock", "Unlock", "unlock", "Unlock the truck?"],
  ["horn", "Horn & lights", "horn", "Sound the horn?"],
  ["status", "Refresh", "refresh", ""],
];

function truckWords(t) {
  if (!t) return { state: "Truck", facts: "" };
  // A read older than a remote start lasts can't say the engine is on now.
  if (t.ignition_on && Date.now() - toMs(t.at) > TRUCK_LIVE_MS) t = { ...t, ignition_on: null };
  const state = t.ignition_on ? "Running" : t.locked === true ? "Locked" : t.locked === false ? "Unlocked" : "Truck";
  const facts = [];
  if (t.ignition_on) facts.push("On");
  if (!t.ignition_on && t.ignition_on != null) facts.push("Off");
  if (t.range_miles != null) facts.push(`${Math.round(t.range_miles)} mi range`);
  if (Array.isArray(t.low_tires) ? t.low_tires.length : t.low_tires) facts.push("Low tire");
  const at = toMs(t.at);
  if (at) facts.push(`last read ${ago(at)}`);
  return { state, facts: facts.join(" · ") };
}

// How old the truck's last report is, short: "3 hr ago", "17 d ago".
function oldness(t) {
  const h = Number(t?.hours_old);
  if (!Number.isFinite(h) || h < 2) return "";
  return h < 48 ? `${Math.round(h)} hr ago` : `${Math.round(h / 24)} d ago`;
}

const TRUCK_BUSY = { start: "Starting…", stop: "Stopping…", lock: "Locking…", unlock: "Unlocking…",
  horn: "Sounding the horn…", status: "Refreshing…" };

function truckLine() {
  if (truckBusy) return TRUCK_BUSY[truckBusy] || "Working…";
  if (truckError) return "No answer";
  const t = truck?.truck;
  if (!t) return "Status";
  const w = truckWords(t);
  const old = oldness(t);
  return old ? `${w.state}, ${old}` : [w.state, t.range_miles != null ? `${Math.round(t.range_miles)} mi` : ""].filter(Boolean).join(" · ");
}

async function loadTruck(force) {
  if (!force && Date.now() - truckAt < TRUCK_FRESH_MS) return;
  truckAt = Date.now();
  const r = await pi("status");
  truckError = !r.ok;
  if (r.ok && r.data) truck = r.data;
  renderTruck();
  dirty();
}

async function loadRoutine() {
  const r = await pi("routine");
  if (r.ok && r.data) { routine = r.data; routineError = ""; }
  else routineError = r.error || "The routine’s status didn’t answer.";
  renderRoutine();
}

let truckResult = null;
const confirming = {};
function renderTruck() {
  const hero = $("truckHero");
  const t = truck?.truck;
  const w = truckWords(t);
  hero.replaceChildren();
  const body = el("div");
  let g;
  if (truckError) {
    const at = toMs(t?.at);
    g = iconEl("div", "big-glyph", "alert");
    body.append(el("div", "state", "No answer"), el("div", "facts", at ? `last read ${ago(at)}` : ""),
      el("div", "say", "The truck service didn’t answer. Sunday will try again when you press Refresh."));
  } else {
    g = iconEl("div", "big-glyph", t?.ignition_on ? "engine" : t?.locked === false ? "unlock" : t?.locked ? "lock" : "truck");
    body.append(el("div", "state", t ? w.state : truck ? "No status yet" : "Truck"), el("div", "facts", t ? w.facts : "Sunday hasn’t read the truck yet."));
    if (t?.say) body.append(el("div", "say", t.say));
  }
  hero.append(g, body);

  const box = $("truckButtons");
  box.replaceChildren(...TRUCK_ACTIONS.map(([key, label, glyph, ask]) => {
    const b = button("tile");
    const gl = el("span", "glyphs");
    gl.innerHTML = truckBusy === key ? SPINNER : icon(glyph);
    b.append(gl, el("span", "t1", confirming[key] ? "Tap to confirm" : label));
    b.classList.toggle("confirm", !!confirming[key]);
    // The busy tile stays full strength; truckAction still ignores clicks while a command runs.
    b.disabled = !!truckBusy && truckBusy !== key;
    b.title = ask || label;
    b.addEventListener("click", () => truckAction(key, ask));
    return b;
  }));
  const res = $("truckResult");
  res.hidden = !truckResult && !truckBusy;
  if (truckBusy) {
    res.textContent = "Waiting on the truck. This can take up to a minute.";
    res.classList.remove("bad");
  } else if (truckResult) {
    res.replaceChildren(iconEl("span", "glyph-sm", truckResult.ok ? "check" : "alert"), document.createTextNode(truckResult.say));
    res.classList.toggle("bad", !truckResult.ok);
  }
}

async function truckAction(key, ask) {
  if (truckBusy) return;
  if (ask && !confirming[key]) {
    for (const k of Object.keys(confirming)) delete confirming[k];
    confirming[key] = setTimeout(() => { delete confirming[key]; renderTruck(); }, 4000);
    renderTruck();
    return;
  }
  clearTimeout(confirming[key]);
  delete confirming[key];
  truckBusy = key;
  truckResult = null;
  renderTruck();
  dirty();
  const r = await pi("truck", { do: key });
  truckBusy = null;
  if (r.ok && r.data) {
    truckResult = { ok: r.data.ok !== false, say: r.data.say || (r.data.ok ? "Done." : "The truck didn’t answer.") };
    if (r.data.status) { truck = r.data.status; truckAt = Date.now(); truckError = false; }
  } else truckResult = { ok: false, say: r.error || "The truck didn’t answer." };
  renderTruck();
  dirty();
}

const OUTCOME = {
  done: ["check", ""], "test-go": ["check", "Test"], skipped: ["skip", ""], "test-skip": ["skip", "Test"],
  failed: ["alert", ""], error: ["alert", ""],
};

function renderRoutine() {
  const slots = $("truckRoutine"), runs = $("truckRuns");
  slots.replaceChildren();
  runs.replaceChildren();
  if (!routine) {
    if (routineError) slots.append(group("Routine", [el("div", "note-line", routineError)]));
    return;
  }
  if (routine.slots?.length) {
    slots.append(group("Routine", routine.slots.map((s) => {
      const next = toMs(s.next);
      return item({ lead: "clock", title: s.title || s.slot, text: s.detail || "", side: { text: next ? `Next ${new Date(next).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}` : "" } });
    })));
  }
  if (routine.runs?.length) {
    runs.append(group("Recent runs", routine.runs.slice(0, 8).map((r) => {
      const [glyph] = OUTCOME[r.outcome] || (r.outcome ? ["alert"] : ["clock"]);
      const row = item({ lead: glyph, leadInk: r.outcome === "done", title: r.title || "Truck routine", text: r.body || "", clip: true,
        side: { text: toMs(r.finished) ? ago(toMs(r.finished)) : r.day || "" } });
      if (r.test) row.querySelector(".title").append(el("span", "tag", "Test"));
      return row;
    })));
  }
  if (routine.holidays?.length) {
    runs.append(group("Mornings off", routine.holidays.slice(0, 5).map((h) => item({ lead: "skip", title: h.name, side: { text: h.date || "" } }))));
  }
}
