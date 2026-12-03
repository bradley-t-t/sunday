"use strict";
// The popup's Routines page.

// Everything that runs on a clock, in one place: the Core's own routines (its crontab and
// timers, read where they live by RoutineService.py) and the routines in Claude, which this app reads
// with the same claude.ai sign-in as the chats and hands to the Core, so the phone sees them too.
// The list goes by what is happening and what runs next; the one picked opens over it: its
// schedule, how its last run went, what it does, and the end of its log.
let routines = null, routinesError = "", routinesTimer = null, routinesLoading = false;
let cloudState = "unknown";            // unknown | kept | connected | signin | error
let routinePick = null, routineFilter = "all", routineQuery = "";
const routineLogs = new Map();         // id -> { lines, at } | { loading } | { failed }
const ROUTINE_FILTERS = [["all", "All"], ["failing", "Failing"]];
const ROUTINE_WORDS = { running: "Running", failed: "Failed", ok: "Healthy", paused: "Paused", "": "Scheduled" };
const ROUTINE_DOT = { running: "working", failed: "error", ok: "idle", paused: "closed", "": "idle" };

async function loadRoutines(force) {
  clearTimeout(routinesTimer);
  if (routinesLoading) return;
  routinesLoading = true;
  try { takeRoutines(await pi("routines")); } finally { routinesLoading = false; }
  renderRoutines(true);
  // The routines in Claude are read now and then (every five minutes at most), and the list is
  // read again from the Core once they have been passed on.
  if (api.claudeRoutines) {
    api.claudeRoutines(force).then(async (r) => {
      cloudState = r?.ok ? "connected" : r?.signin ? "signin" : r?.connected === false ? "error" : cloudState;
      if (r?.ok && r.fresh !== false) takeRoutines(await pi("routines"));
      renderRoutines(true);
    }).catch((e) => console.error("reading the routines in Claude failed", e));
  }
  if (tab === "routines" && !page && shown.visible) routinesTimer = setTimeout(() => loadRoutines(), 60000);
}

function takeRoutines(r) {
  if (r?.ok && Array.isArray(r.data?.core)) {
    routines = r.data;
    routinesError = "";
    if (cloudState === "unknown" && (r.data.cloud || []).length) cloudState = "kept";
  } else routinesError = r?.error || r?.data?.reason || "The routines didn’t answer.";
}

const msOf = (s) => (s ? s * 1000 : null);
function allRoutines() {
  const core = (routines?.core || []).map((r) => ({ ...r }));
  const cloud = (routines?.cloud || []).map((r) => ({ ...r, result: r.enabled === false ? "paused" : r.result || "" }));
  const rank = { running: 0, failed: 1 };
  return [...core, ...cloud].sort((a, b) => (rank[a.result] ?? 5) - (rank[b.result] ?? 5)
    || (a.next == null) - (b.next == null) || (a.next || 0) - (b.next || 0) || a.name.localeCompare(b.name));
}

const routinePasses = {
  all: () => true,
  failing: (r) => r.result === "failed",
};

function routineMatches(r, q) {
  return hasWords(`${r.name} ${r.schedule || ""} ${r.about || ""} ${r.summary || ""}`, q);
}

// Where a routine falls in the list: what is happening, then by when it runs next.
function routineBucket(r, now) {
  if (r.result === "running") return "Running now";
  if (r.result === "failed") return "Failing";
  if (r.result === "paused" || r.enabled === false) return "Paused";
  const next = msOf(r.next);
  if (!next) return "Not scheduled";
  if (next - now < 3600000) return "Within the hour";
  const t = new Date(now);
  const end = new Date(t.getFullYear(), t.getMonth(), t.getDate() + 1).getTime();
  if (next < end) return "Later today";
  if (next < end + DAY_MS) return "Tomorrow";
  return "This week";
}

// How long until a time, as short as a list can hold it: in 4m, in 2h, Tue.
function untilShort(ms) {
  if (!ms) return "";
  const s = (ms - Date.now()) / 1000;
  if (s < 60) return "now";
  if (s < 3600) return `in ${Math.round(s / 60)}m`;
  if (s < 86400) return `in ${Math.round(s / 3600)}h`;
  return new Date(ms).toLocaleDateString(undefined, { weekday: "short" });
}
function untilLong(ms) {
  if (!ms) return "";
  const s = (ms - Date.now()) / 1000;
  const at = new Date(ms).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }).replace(/\s/g, "\u00a0");
  if (s < 60) return "Any moment";
  if (s < 3600) return `In ${Math.round(s / 60)} min · ${at}`;
  if (s < 86400 && new Date(ms).getDate() === new Date().getDate()) return `Today ${at}`;
  if (s < 2 * 86400) return `Tomorrow ${at}`;
  return longWhen(ms);
}

function routineRow(r) {
  let sub = el("span", "c-sub", r.schedule || "");
  if (routineFilter === "failing" && r.summary) {
    const both = document.createDocumentFragment();
    both.append(sub, el("span", "c-sub", r.summary));
    sub = both;
  }
  const hot = r.result === "running" || r.result === "failed";
  return listRow({ id: r.id, picked: routinePick === r.id, dot: ROUTINE_DOT[r.result] || "idle", title: r.name,
    time: hot ? ROUTINE_WORDS[r.result] : r.result === "paused" ? "Paused" : untilShort(msOf(r.next)),
    timeCls: r.result === "failed" ? " failed" : "", sub,
    onOpen: () => openRoutineDetail(r.id) });
}

function pickRoutine(id, scroll) {
  routinePick = id;
  renderRoutines(true);
  if (scroll) scrollToRow("rList", id);
}

function openRoutineDetail(id) {
  routinePick = id;
  routineOpen = true;
  showDetail("rDetail", renderRoutines);
}

function renderRoutines(force) {
  if (!$("rList")) return;
  const now = Date.now();
  const every = allRoutines();
  const q = routineQuery.trim().toLowerCase();
  const found = every.filter((r) => routineMatches(r, q));
  const shownList = found.filter(routinePasses[routineFilter]);
  const key = JSON.stringify([shownList.map((r) => [r.id, r.result, r.next, r.last, r.name]), routinePick, routineFilter, q,
    cloudState, routinesError, !!routines, Math.floor(now / 60000)]);
  const list = $("rList");
  if (!force && list.dataset.key === key) return;
  list.dataset.key = key;

  $("rFilter").replaceChildren(...ROUTINE_FILTERS.map(([k, label]) => {
    const b = button();
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(routineFilter === k));
    b.className = routineFilter === k ? "on" : "";
    const n = found.filter(routinePasses[k]).length;
    b.append(document.createTextNode(label), el("span", `n${k === "failing" && n ? " bad" : ""}`, n || k === "failing" ? String(n) : ""));
    b.addEventListener("click", () => { routineFilter = k; renderRoutines(true); });
    return b;
  }));

  const out = groupedRows(shownList, (r) => routineBucket(r, now), routineRow);
  if (!out.length) {
    if (routines && !q && routineFilter === "failing") {
      const empty = el("div", "empty");
      empty.append(iconEl("div", "empty-mark", "check"), el("div", "empty-title", "Nothing is failing"),
        el("div", "empty-text", "Every routine ran clean last time."));
      out.push(empty);
    } else {
      out.push(el("div", "cl-empty", !routines ? (routinesError || "Reading the routines…")
        : q ? `Nothing matches “${routineQuery.trim()}”.` : "No routines yet."));
    }
  }
  const top = list.scrollTop;
  list.replaceChildren(...out);
  list.scrollTop = top;

  // The foot: what the list holds, and the cloud's sign-in while there isn't one.
  const nCore = every.filter((r) => r.on === "core").length, nCloud = every.filter((r) => r.on === "cloud").length;
  if (cloudState === "signin" || (cloudState === "unknown" && !nCloud)) {
    signInFoot($("rFoot"), "Bring in the rest of the routines", "Sign in once and they join this list.",
      cloudState === "unknown", () => loadRoutines(true));
  } else {
    const kept = routines?.cloud_at ? msOf(routines.cloud_at) : null;
    countFoot($("rFoot"), `${plural(nCore + nCloud, "routine", "routines")}.`,
      routinesError || (kept && Date.now() - kept > 15 * 60000 ? `Some as of ${ago(kept)}` : ""),
      () => { routineLogs.clear(); loadRoutines(true); });
  }

  renderRoutineDetail(shownList.find((r) => r.id === routinePick) || null);
}

function renderRoutineDetail(r) {
  const box = $("rDetail");
  const logged = r && routineLogs.get(r.id);
  const key = JSON.stringify([r && [r.id, r.result, r.next, r.last, r.summary, r.about, r.schedule], logged, Math.floor(Date.now() / 60000)]);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.scrollTop = 0;
  if (!r) { emptyDetail(box, "repeat", "Pick a routine", "Its schedule, its last run and what it does show here."); return; }
  // A Core routine's log is read when it's first picked, and again after a minute.
  if (r.on === "core" && (!logged || (!logged.loading && Date.now() - (logged.at || 0) > 60000))) {
    routineLogs.set(r.id, { ...(logged || {}), loading: !logged?.lines });
    pi("routineLog", { id: r.id }).then((x) => {
      routineLogs.set(r.id, x.ok && x.data?.ok ? { lines: x.data.lines || [], at: Date.now() } : { failed: true, at: Date.now() });
      if (routinePick === r.id) renderRoutineDetail(r);
    }).catch((e) => console.error("showing a routine's log failed", e));
  }

  const inner = el("div", "cd-inner");
  const top = el("div", "cd-top");
  const state = r.result || (r.enabled === false ? "paused" : "");
  top.append(statePill(ROUTINE_DOT[state] || "idle", ROUTINE_WORDS[state] ?? "Scheduled"));
  inner.append(top, el("h2", "cd-title", r.name));

  const facts = el("div", "cd-facts");
  if (r.schedule) facts.append(fact("Runs", r.schedule));
  facts.append(fact("Next", state === "paused" ? "Paused" : r.next ? untilLong(msOf(r.next)) : "Not scheduled"));
  facts.append(fact("Last", r.last ? ago(msOf(r.last)) : "No record"));
  if (r.model) facts.append(fact("Model", r.model.replace(/^claude-/, "").replace(/-(\d+)-(\d+)$/, " $1.$2").replace(/^./, (c) => c.toUpperCase())));
  inner.append(facts);

  if (r.summary) inner.append(section("How the last run went", stands(r.result === "failed" ? "alert" : "check", r.summary)));

  if (r.about) {
    const about = el("p", `cd-about${r.about.length > 420 ? " clamped" : ""}`, r.about);
    const sec = section("What it does", about);
    if (r.about.length > 420) {
      const more = button("cd-more", "Show all");
      more.addEventListener("click", () => { const open = about.classList.toggle("clamped"); setText(more, open ? "Show all" : "Show less"); });
      sec.append(more);
    }
    inner.append(sec);
  }

  if (r.on === "core") {
    if (logged?.lines?.length) {
      const pre = el("pre", "cd-log scroller", logged.lines.join("\n"));
      inner.append(section("Latest output", pre));
      requestAnimationFrame(() => { pre.scrollTop = pre.scrollHeight; });
    } else {
      inner.append(section("Latest output", el("div", "cd-loading", logged?.loading ? "Reading it…" : logged?.failed ? "It couldn’t be read just now." : "Nothing written yet.")));
    }
  }
  box.replaceChildren(inner);
}

$("rSearchGlyph").innerHTML = icon("search");
$("rSearch").addEventListener("input", (e) => { routineQuery = e.target.value; renderRoutines(true); });
listKeys("routines", $("rSearch"), $("rList"), {
  query: () => routineQuery,
  clear: () => { routineQuery = ""; renderRoutines(true); },
  isOpen: () => routineOpen,
  picked: () => routinePick,
  pick: (id) => pickRoutine(id, true),
  enter: () => {
    if (routineOpen || !routinePick) return false;
    openRoutineDetail(routinePick);
    return true;
  },
});
setInterval(() => { if (shown.visible && tab === "routines") renderRoutines(); }, 30000);
