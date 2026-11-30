// Sample data for the preview: window.sunday as the app's preload gives it, answering from
// fixtures instead of the Core, the Claude app and claude.ai. Nothing here reaches anything.
const Q = new URLSearchParams(location.search);
const now = Date.now(), sec = now / 1000;
const H = 3600 * 1000, D = 24 * H;
const past = (id, title, ago, extra) => ({ id, title, status: "closed", since: now - ago, at: now - ago, created: now - ago - 2 * H, summary: "", project: "", link: "claude://claude.ai/epitaxy/local_" + id, turns: 4, asked: "", said: "", on: "desk", ...extra });
const PAST = [
  past("p1", "Device Cleanup", 50 * 60 * 1000, { summary: "Pi, PC and Mac cleaned; daily sweep scheduled on the Pi", turns: 1, asked: "Clean up every device and set a daily sweep", said: "Done. The Pi, PC and Mac are cleared of old and dead items, with a safety archive on each." }),
  past("p2", "TaylorURL Recap", 5 * H, { summary: "TaylorURL 2-week catch-up: 256 changes across 14 projects", project: "taylorurl-com", turns: 3 }),
  past("p3", "Claude Model Unlock", 9 * H, { summary: "Fable re-enabled on Mac, Pi and PC; all three answer", status: "idle" }),
  past("p4", "Mac Chrome Launch Fix", 1.2 * D, { summary: "Chrome no longer auto-opens at session start; verified after restart" }),
  past("p5", "Windows backup check", 2.5 * D, { summary: "Backups run nightly; last one verified", on: "pc" }),
  past("p6", "Figma Nightly Cleanup", 3.2 * D, { summary: "Figma sign-in needed; nightly cleanup didn't run" }),
  past("p7", "PC driver update", 8 * D, { status: "error", on: "pc" }),
  past("p8", "Corner Shop Fix", 12 * D, { summary: "Search fixed and deployed; logs clean", project: "smyrna-tools" }),
];
const WEB = [
  { id: "chat-1", uuid: "00000000-0000-0000-0000-000000000001", org: "o", title: "SE Texas Sales Zones", summary: "", at: now - 3 * H, created: now - 2 * D, since: now - 3 * H, project: "", link: "claude://claude.ai/chat/1", kind: "chat" },
  { id: "chat-2", uuid: "00000000-0000-0000-0000-000000000002", org: "o", title: "Dispatch Cheat Sheet", summary: "", at: now - 1.5 * D, created: now - 4 * D, since: now - 1.5 * D, project: "", link: "claude://claude.ai/chat/2", kind: "chat" },
  { id: "chat-3", uuid: "00000000-0000-0000-0000-000000000003", org: "o", title: "Office Cable Management Supplies", summary: "", at: now - 6 * D, created: now - 6 * D, since: now - 6 * D, project: "", link: "claude://claude.ai/chat/3", kind: "chat" },
];
const ROUTINES_FIX = (() => {
  const t = (r) => ({ ...r, next: r.n == null ? null : sec + r.n, last: r.l == null ? null : sec - r.l });

})();
const ROUTINE_LOG = ["# Speech audit, 2026-11-29 8:20 PM", "", "Last 1 hour(s): 15 heard, 0 said, 0 cut off, 0 stale replies dropped before speaking.", "", "No repeats or stale answers.", "", "ROUTINE-STATUS: ok"];
const FIX = {
  routines: { ok: true, data: ROUTINES_FIX },
  routineLog: { ok: true, data: { ok: true, lines: ROUTINE_LOG } },
  history: { ok: true, data: { past: PAST } },
  status: { ok: true, data: { truck: { ignition_on: false, locked: true, range_miles: 212, at: sec - 900, hours_old: 0.2, say: "It’s locked and parked at home with 212 miles of range." } } },
  routine: { ok: true, data: {
    slots: [{ title: "Morning start", detail: "Starts the truck at 6:40 on workdays so it’s warm.", next: sec + 3600 * 11 },
            { title: "Lock check", detail: "Locks it at 9 pm if it’s open.", next: sec + 3600 * 2 }],
    runs: [{ title: "Morning start", body: "Started at 6:40 and ran 10 minutes.", outcome: "done", finished: sec - 3600 * 13 },
           { title: "Lock check", body: "Already locked.", outcome: "done", finished: sec - 3600 * 22 },
           { title: "Morning start", body: "Skipped: Thanksgiving.", outcome: "skipped", finished: sec - 3600 * 85 }],
    holidays: [{ name: "Christmas Day", date: "Dec 25" }, { name: "New Year’s Day", date: "Jan 1" }] } },
  jobs: { ok: true, data: { jobs: [
    { id: 41, label: "Update the TaylorURL pricing page", status: "running", where: "mac", started: sec - 640, asked: "update the pricing page" },
    { id: 40, label: "Find last month’s fuel receipts", status: "done", result: "Found 14 receipts, $612 in all.", ended: sec - 3000 },
    { id: 39, label: "Check the dispatch report", status: "failed", error: "Tracker didn’t answer.", ended: sec - 7200 } ], describe: "" } },
  health: { ok: true, data: { model: "claude-opus-5-5", tts: { elevenlabs: true, voice: "Sunday" }, uptime_s: 200000 } },
};
window.sunday = {
  servers: () => new Promise(() => {}), machine: async () => "mac",
  connection() {}, voice() {}, light() {}, onComputerAudio() {}, onToggleVoice() {}, overlay() {},
  hide() {}, quit() {}, touched() {}, wide() {},
  onShown(cb) { window.__shown = cb; }, onOpenTab() {},
  tray() {}, live() {},
  claudeRoutines: async () => ({ ok: true, fresh: false }),
  pi: async (kind) => FIX[kind] || { ok: false, error: "no fixture" },
  webChats: async () => Q.get("web") === "1" ? { ok: true, connected: true, chats: WEB } : { ok: false, signin: true },
  webChat: async () => ({ ok: true, asked: "Which zones overlap between the two reps?", said: "Zones 3 and 7 overlap along I-10 between Springfield and Beaumont. I'd give 3 to Mike and split 7 at Winnie.", turns: 6 }),
  webChatsSignIn: async () => true,
  openLink: () => {},
  settings: async () => ({ ear: true, live: true, frame: true, login: true, version: "1.4.0", platform: Q.get("platform") === "win" ? "win32" : "darwin" }),
  set: async (k, v) => ({ [k]: v }),
  canvas() {}, canvasClose() {}, canvasSpeaking() {}, detailsRect() {}, detailsClose() {},
  onCanvasOpen() {}, onCanvasReport() {}, onCanvasClosedHere() {}, onCaption() {}, captionHeight() {}, captionClick() {},
};
const st = document.createElement("style");
st.textContent = `html { background: ${Q.get("theme") !== "light"
  ? "radial-gradient(80% 60% at 20% 10%, #3a3f4a, transparent), radial-gradient(70% 60% at 90% 80%, #2a2420, transparent), #121316"
  : "radial-gradient(80% 60% at 20% 10%, #ffffff, transparent), radial-gradient(70% 60% at 90% 80%, #d9dde4, transparent), #eceef2"}; }`;
document.head.append(st);
const st2 = document.createElement("style");
// Headless Chrome keeps its window at least 500 wide, so the popup's width is set here.
st2.textContent = `*, *::before, *::after { animation-duration: 0s !important; animation-delay: 0s !important; transition: none !important; }
html, body { width: ${Q.get("tab") === "details" ? 680 : 400}px; }`;
document.head.append(st2);
