"use strict";
// The caption strip shown by the mark while the popup is closed. PopupView.js decides what it says.
const api = window.sunday;
$("mark").innerHTML = SUN;
$("pill").innerHTML = pillHTML();

api.onCaption((c) => {
  if (!c) return;
  const muted = c.kind === "muted";
  setPill($("pill"), muted ? { ...c, label: "Mic off", on: false, look: "glyph", glyph: "micOff" } : c);
  setText($("who"), muted ? "" : c.who || "");
  setText($("said"), c.said);
  $("said").className = `said${c.quiet ? " quiet" : ""}${c.partial ? " tail" : ""}`;
});

new ResizeObserver(() => api.captionHeight(Math.ceil($("cap").getBoundingClientRect().height))).observe($("cap"));
document.addEventListener("click", () => api.captionClick());
