"use strict";
// The live caption: a small glass strip by Sunday's mark while the speaker talks to Sunday with the popup
// closed. Sunday's mark, then the state and who is talking, then the speaker's words as they are heard and
// the answer for a moment. Clicking it opens the popup. PopupView.js decides what it says.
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
