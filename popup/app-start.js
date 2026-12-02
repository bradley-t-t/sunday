"use strict";
// The popup's keys and its start, loaded after every other script.

// ---------------------------------------------------------------- keys

for (const ev of ["pointerdown", "keydown"]) document.addEventListener(ev, () => api.touched(), { capture: true, passive: true });

// Cmd (Ctrl on Windows) and a number for the tabs, comma for the settings, Escape for back and,
// at the top, for closing the popup.
document.addEventListener("keydown", (e) => {
  const mod = e.metaKey || e.ctrlKey;
  if (mod && /^[1-5]$/.test(e.key)) { e.preventDefault(); showTab(TABS[Number(e.key) - 1][0]); return; }
  if (mod && e.key === ",") { e.preventDefault(); showTab("settings"); return; }
  if (e.key === "Escape") { e.preventDefault(); back(); }
});

// ---------------------------------------------------------------- start

(async () => {
  showTab("home");
  await loadSettings(false);
  renderTruck();
  renderJobs();
  render();
  connect().catch((e) => console.error("connecting failed", e));
  setTimeout(() => loadJobs(), 3000);
})().catch((e) => console.error("starting the popup failed", e));
