"use strict";
// The live caption: a small glass strip by Sunday's mark while the speaker talks to Sunday with the popup
// closed. The speaker's words as they are heard, the step it is on while it works, then the answer for a
// moment. Clicking it opens the popup. PopupView.js decides what it says.
const api = window.sunday;
$("pill").innerHTML = pillHTML();

api.onCaption((c) => {
  if (!c) return;
  setPill($("pill"), c);
  setText($("asked"), c.asked);
  $("asked").className = `asked${c.step ? " plain" : ""}`;
  setText($("at"), c.at);
  setText($("said"), c.said);
  $("said").className = `said${c.quiet ? " quiet" : ""}${c.partial ? " tail" : ""}`;
});

new ResizeObserver(() => api.captionHeight(Math.ceil($("cap").getBoundingClientRect().height))).observe($("cap"));
document.addEventListener("click", () => api.captionClick());
