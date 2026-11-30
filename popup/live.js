"use strict";
// The live caption: a small glass strip under Sunday's mark in the menu bar while he is talking to
// Sunday and the window is closed. His words as they are heard, the step it is on while it works,
// then the answer for a moment. Clicking it opens the menu. app.js decides what it says.
const api = window.sunday;
const $ = (id) => document.getElementById(id);
const ICONS = {
  alert: '<path d="M12 4l9 16H3z"/><path d="M12 10v4.5M12 17.4v.1"/>',
  micOff: '<path d="M15 9.5V6a3 3 0 0 0-5.6-1.5M9 9v2a3 3 0 0 0 4.7 2.5M5.5 11a6.5 6.5 0 0 0 10.4 5.2M18.5 11a6.4 6.4 0 0 1-.6 2.7M12 17.5V21M8.5 21h7M4 4l16 16"/>',
};
const SPINNER = `<svg class="spinner" viewBox="0 0 16 16" aria-hidden="true">${
  Array.from({ length: 8 }, (_, i) => `<path d="M8 1.6v3" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" opacity="${(1 - i * 0.11).toFixed(2)}" transform="rotate(${-i * 45} 8 8)"/>`).join("")
}</svg>`;
$("pill").innerHTML = `<span class="ind"><i class="dot"></i><span class="bars"><i></i><i></i><i></i><i></i></span>${SPINNER}`
  + `<svg class="glyph i sm" viewBox="0 0 24 24" aria-hidden="true"></svg></span><span class="pill-label"></span>`;

const set = (node, text) => { if (node.textContent !== (text || "")) node.textContent = text || ""; };

api.onCaption((c) => {
  if (!c) return;
  const pill = $("pill");
  pill.className = `pill${c.on ? " on" : ""} look-${c.look}`;
  if (c.look === "glyph") pill.querySelector(".glyph").innerHTML = ICONS[c.glyph] || "";
  set(pill.querySelector(".pill-label"), c.label);
  set($("asked"), c.asked);
  $("asked").className = `asked${c.step ? " plain" : ""}`;
  set($("at"), c.at);
  set($("said"), c.said);
  $("said").className = `said${c.quiet ? " quiet" : ""}${c.partial ? " tail" : ""}`;
});

new ResizeObserver(() => api.captionHeight(Math.ceil($("cap").getBoundingClientRect().height))).observe($("cap"));
document.addEventListener("click", () => api.captionClick());
