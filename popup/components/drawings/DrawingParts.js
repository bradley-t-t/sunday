"use strict";
// What the popup (views/popups, views/*), the live caption (CaptionView.js) and the details sheet (DetailsView.js) draw
// with. Each page loads this before its own script, which uses these names as globals.

const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function button(cls, text) {
  const b = el("button", cls, text);
  b.type = "button";
  return b;
}

// Only touches the node when the text differs.
function setText(node, text) {
  text = text ?? "";
  if (node.textContent !== text) node.textContent = text;
}

// Line icons on a 24-point grid.
const ICONS = {
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
  micOff: '<path d="M15 9.5V6a3 3 0 0 0-5.6-1.5M9 9v2a3 3 0 0 0 4.7 2.5M5.5 11a6.5 6.5 0 0 0 10.4 5.2M18.5 11a6.4 6.4 0 0 1-.6 2.7M12 17.5V21M8.5 21h7M4 4l16 16"/>',
  voice: '<path d="M4 10.5v3M8 7.5v9M12 4.5v15M16 8.5v7M20 10.5v3"/>',
  laptop: '<rect x="4.5" y="5" width="15" height="10.5" rx="1.6"/><path d="M2.5 19h19"/>',
  stop: '<rect x="6.5" y="6.5" width="11" height="11" rx="2.2"/>',
  truck: '<path d="M2.5 7.5h11v8.5h-11zM13.5 10.5h4l3 3.2v2.3h-7"/><circle cx="6.5" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>',
  activity: '<path d="M3 12h4l2.5-6 5 12 2.5-6H21"/>',
  gear: '<path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h7M15 17h5"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="13" cy="17" r="2"/>',
  power: '<path d="M12 3.5v8"/><path d="M7.1 6.6a7 7 0 1 0 9.8 0"/>',
  expand: '<path d="M14 4h6v6M10 20H4v-6M20 4l-6.5 6.5M4 20l6.5-6.5"/>',
  home: '<path d="M4 10.5L12 4l8 6.5V19a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19z"/><path d="M9.5 20.5v-6h5v6"/>',
  send: '<path d="M12 19V5M6 11l6-6 6 6"/>',
  refresh: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4"/>',
  repeat: '<path d="M4.5 11V9.5A3 3 0 0 1 7.5 6.5h11M15.5 3.5l3 3-3 3M19.5 13v1.5a3 3 0 0 1-3 3h-11M8.5 20.5l-3-3 3-3"/>',
  lock: '<rect x="5.5" y="10.5" width="13" height="10" rx="2"/><path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 7 0v3"/>',
  unlock: '<rect x="5.5" y="10.5" width="13" height="10" rx="2"/><path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 6.8-1.2"/>',
  engine: '<path d="M12 3.5v8"/><path d="M7.1 6.6a7 7 0 1 0 9.8 0"/>',
  horn: '<path d="M4 10v4h3l6 4V6L7 10z"/><path d="M16.5 9a4 4 0 0 1 0 6M19 6.5a7.5 7.5 0 0 1 0 11"/>',
  check: '<path d="M5.5 12.5l4.2 4.2 8.8-9.4"/>',
  alert: '<path d="M12 4l9 16H3z"/><path d="M12 10v4.5M12 17.4v.1"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  skip: '<path d="M6 6l8 6-8 6zM17.5 6v12"/>',
  open: '<path d="M9 5h10v10M19 5L6 18"/>',
  back: '<path d="M14.5 6l-6 6 6 6"/>',
  core: '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7.5"/>',
  search: '<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>',
  chat: '<path d="M5 5.5h14a1.5 1.5 0 0 1 1.5 1.5v8.5A1.5 1.5 0 0 1 19 17h-8.5L6 20.5V17H5a1.5 1.5 0 0 1-1.5-1.5V7A1.5 1.5 0 0 1 5 5.5z"/><path d="M8 10h8M8 13h5"/>',
};
const icon = (name, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`;

function iconEl(tag, cls, name) {
  const e = el(tag, cls);
  e.innerHTML = icon(name);
  return e;
}

// Sunday's mark: a solid sun with eight short rounded rays.
const SUN = `<svg class="sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.6" fill="currentColor"/><g stroke="currentColor" stroke-width="2" stroke-linecap="round">${
  Array.from({ length: 8 }, (_, i) => `<path d="M12 2.4v2.2" transform="rotate(${i * 45} 12 12)"/>`).join("")
}</g></svg>`;

const SPINNER = `<svg class="spinner" viewBox="0 0 16 16" aria-hidden="true">${
  Array.from({ length: 8 }, (_, i) => `<path d="M8 1.6v3" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" opacity="${(1 - i * 0.11).toFixed(2)}" transform="rotate(${-i * 45} 8 8)"/>`).join("")
}</svg>`;

// The voice state: its word with a dot, level bars, the spinner or a glyph.
// view: { label, on, look: "dot" | "bars" | "spin" | "glyph", glyph: an ICONS name }.
function pillHTML() {
  return `<span class="ind"><i class="dot"></i><span class="bars"><i></i><i></i><i></i><i></i></span>${SPINNER}`
    + `<svg class="glyph i sm" viewBox="0 0 24 24" aria-hidden="true"></svg></span><span class="pill-label"></span>`;
}

function setPill(node, view) {
  if (!node.firstChild) node.innerHTML = pillHTML();
  const cls = `pill${view.on ? " on" : ""} look-${view.look}`;
  if (node.className !== cls) node.className = cls;
  if (view.look === "glyph") {
    const g = node.querySelector(".glyph");
    if (g.dataset.name !== view.glyph) { g.dataset.name = view.glyph; g.innerHTML = ICONS[view.glyph] || ""; }
  }
  setText(node.querySelector(".pill-label"), view.label);
}
