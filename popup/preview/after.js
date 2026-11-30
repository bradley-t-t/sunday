// Runs after app.js in the preview: puts the sample data in place and opens the page the
// query names (tab=home|conversations|routines|activity|truck|dialogue|settings|details,
// theme=light|dark, plus each page's own: filter, q, pick, rpick, web=1, chats=0, mind=0,
// thread=0, live=1, task=1, doing=1).
// Light: drop the stylesheet's dark rules, since headless Chrome follows the Mac's own appearance.
if (Q.get("theme") === "light") {
  for (const sheet of document.styleSheets) {
    try {
      for (let i = sheet.cssRules.length - 1; i >= 0; i--) {
        const r = sheet.cssRules[i];
        if (r.media && /prefers-color-scheme:\s*dark/.test(r.media.mediaText)) sheet.deleteRule(i);
      }
    } catch (_) {}
  }
}
setTimeout(() => {
  connected = true; everConnected = true;
  devices = { ears: ["mac"], cubes: ["kitchen"], hw_muted: [] };
  elevenlabs = true;
  const ms = Date.now();
  if (Q.get("chats") !== "0") setChats([
    { id: "a", title: "Sunday Menu Bar Redesign", status: "waiting", since: ms - 180000, at: ms, created: ms - 7000000, project: "Sunday", summary: "Conversations page rebuilt; waiting on your sign-in to bring the chats in", asked: "the design of that page on desktop is very basic, fix it and make it useful", said: "It’s rebuilt as a list beside the one you pick. Sign in once at the bottom of the list to bring the chats in.", turns: 14, link: "claude://claude.ai/epitaxy/local_a", on: "desk" },
    { id: "b", title: "Device Cleanup", status: "working", since: ms - 2880000, at: ms },
    { id: "c", title: "Update the TaylorURL pricing page", status: "working", since: ms - 640000, at: ms },
    { id: "d", title: "Corner Shop Code Search", status: "error", since: ms - 300000, at: ms },
    { id: "e", title: "Model Unlock", status: "idle", since: ms - 1500000, at: ms },
    { id: "f", title: "Figma Nightly Cleanup", status: "idle", since: ms - 7200000, at: ms },
  ]);
  if (Q.get("mind") !== "0") setMind({ attention: { conversations: 1.6, sky: 1.35, day: 1.0, truck: 0.9, sites: 0.6, mail: 0.8, operations: 1.1, self: 0.95 }, mood: "Curious", doing: Q.get("doing") === "1" ? "Watching the sky" : "", lately: [
    { id: "m1", kind: "conversations", said: "“Sunday Menu Bar Redesign” has been waiting on you for 3 minutes.", at: ms - 60000, notable: true, open: "conversations", reaction: null },
    { id: "m2", kind: "sky", said: "55° and overcast out. Rain likely around 3 PM.", at: ms - 540000, notable: true, open: "", reaction: "more" },
    { id: "m3", kind: "self", said: "Core at 48°, running light, 57% of memory free. Awake 55 days.", at: ms - 1260000, notable: false, open: "", reaction: null },
    { id: "m4", kind: "truck", said: "The truck is locked with about 220 miles of range.", at: ms - 2100000, notable: false, open: "truck", reaction: null },
    { id: "m5", kind: "sites", said: "All 34 sites answering.", at: ms - 3000000, notable: false, open: "", reaction: "less" },
  ] });
  if (Q.get("thread") !== "0") {
    const add = (id, you, reply, ago) => { const c = makeCard(id); c.you = you; c.heard = true; c.reply = reply; c.at = ms - ago; c.finished = true; c.doneAt = ms - ago + 5000; setState(c, "answered"); return c; };
    add("q1", "What’s on my calendar tomorrow?", "Two things: the Corner call at 10 and dinner with Alex at 7.", 3600000);
    add("q2", "Is the truck locked?", "Yes, it’s locked and parked at home with 212 miles of range.", 1800000);
    add("q3", "How many conversations are in progress?", "Two are in progress, one is waiting on you, and one stopped on an error. The redesign is the one that needs you.", 120000);
    current = cards.get("q3");
    if (Q.get("live") === "1") {
      const c = makeCard("q4"); c.you = "Which conversation needs me?"; c.heard = true; c.at = ms - 4000;
      setState(c, "thinking"); c.steps = ["Reading the conversations", "Checking the redesign"]; current = c;
    }
  }
  if (Q.get("task") === "1") startTask({ id: "t1", label: "Checking your calendar", status: "Reading tomorrow’s events" });
  loadTruck(true); loadRoutine(); loadJobs(); loadSettings(true);
  if (Q.get("tab") === "routines") { if (Q.get("filter")) routineFilter = Q.get("filter"); loadRoutines(true); }
  if (Q.get("tab") === "conversations") { if (Q.get("filter")) convoFilter = Q.get("filter"); if (Q.get("q")) { convoQuery = Q.get("q"); $("cSearch").value = convoQuery; } loadConvos(true); }
  window.__shown(true);
  showTab(Q.get("tab") || "home");
  document.body.classList.remove("arriving");
}, 50);
if (Q.get("pick")) setTimeout(() => { openConvoDetail(Q.get("pick")); }, 600);
if (Q.get("rpick")) setTimeout(() => { openRoutineDetail(Q.get("rpick")); }, 600);
