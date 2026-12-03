"use strict";
// The popup's settings page.

let health = null;

async function loadSettings(withHealth) {
  try { settings = { ...settings, ...(await api.settings()) }; } catch (e) { console.error("reading the settings failed", e); }
  if (withHealth) {
    const r = await pi("health");
    health = r.ok ? r.data : null;
  }
  renderSettings();
  dirty();
}

async function setSetting(key, value) {
  try { settings = { ...settings, ...(await api.set(key, value)) }; } catch (e) { console.error("saving a setting failed", key, e); }
  renderSettings();
  dirty();
}

// A setting on or off, or (choice) one of several in its card, marked with a check like the
// platform's own lists rather than a switch that reads as if each could be on alone.
function switchItem({ lead, title, text, on, disabled, choice, onClick }) {
  const b = button("item");
  b.disabled = !!disabled;
  b.setAttribute("role", choice ? "radio" : "switch");
  b.setAttribute("aria-checked", String(!!on));
  const l = iconEl("span", "lead", lead);
  const body = el("div", "body");
  body.append(el("div", "title", title));
  if (text) body.append(el("div", "text", text));
  const mark = el("span", `${choice ? "pick" : "switch"}${on ? " on" : ""}`);
  if (choice) mark.innerHTML = icon("check");
  b.append(l, body, mark);
  b.addEventListener("click", onClick);
  return b;
}

function kv(k, v) {
  const row = el("div", "kv");
  row.append(el("span", "k", k), el("span", "v", v || "—"));
  return row;
}

function renderSettings() {
  const box = $("settingsBody");
  const scroller = box.parentElement;
  const scroll = scroller.scrollTop;
  box.replaceChildren();
  const mac = el("div", "card-group");
  mac.append(group("This computer", [
    ...(hears() ? [switchItem({ lead: "laptop", title: "Hear its name here", text: "Listens for “Sunday” when no speaker is in reach.", on: settings.ear, onClick: () => setSetting("ear", !settings.ear) })] : []),
    switchItem({ lead: "voice", title: "Live captions", text: "What Sunday hears and says, beside its mark while this is closed.", on: settings.live, onClick: () => setSetting("live", !settings.live) }),
    switchItem({ lead: "expand", title: "Edge glow", text: "A thin light around the screen while Sunday listens.", on: settings.frame, onClick: () => setSetting("frame", !settings.frame) }),
    switchItem({ lead: "power", title: "Start with this computer", on: settings.login, onClick: () => setSetting("login", !settings.login) }),
  ]));
  const voice = el("div", "card-group");
  voice.append(group("Sunday", [
    switchItem({ lead: muted ? "micOff" : "mic", title: "Hearing", text: muted ? "Off. Sunday listens only for “unmute.”" : "On, everywhere Sunday can hear.", on: !muted, disabled: !connected, onClick: () => send({ type: muted ? "unmute" : "mute" }) }),
    switchItem({ lead: "voice", title: "Natural voice", text: elevenlabs ? "Sunday speaks in its natural voice." : "Sunday speaks in its core voice.", on: !!elevenlabs, disabled: !connected || elevenlabs == null, onClick: toggleVoice }),
    switchItem({ lead: "activity", title: "Always listening", text: alwaysOn ? "Talk without its name. Sunday answers what’s meant for it." : "Sunday waits for its name.", on: !!alwaysOn, disabled: !connected || alwaysOn == null, onClick: toggleAlways }),
  ]));
  // Who holds the conversation, one of three; Sunday does the work in every one.
  const talking = el("div", "card-group");
  const talkRow = (mode, lead, title, text) => switchItem({ lead, title, text, choice: true, on: talkMode === mode, disabled: !connected || talkMode == null, onClick: () => pickTalk(mode) });
  talking.append(group("Conversation", [
    talkRow("local", "core", "Core", "Sunday hears you, answers and speaks on its own."),
    talkRow("grok", "activity", "Realtime", "A realtime voice talks with you while Sunday does the work."),
    talkRow("elevenlabs", "voice", "Natural realtime", "Its natural voice talks with you while Sunday does the work."),
  ]));
  const talkCard = talking.querySelector(".card");
  talkCard.setAttribute("role", "radiogroup");
  talkCard.setAttribute("aria-label", "Conversation");
  const about = el("div", "card-group");
  const h = health || {};
  const up = Number(h.uptime_s) || 0;
  const devs = deviceList().map((d) => d.name + (d.on ? "" : " (muted)")).join(", ");
  // With the Core out of reach, only what this computer still knows: when it last heard from it.
  const away = !connected && unreachableSaid;
  const seen = typeof lastSeenAt !== "undefined" && lastSeenAt;
  about.append(group("Core", away ? [
    kv("State", "Out of reach"),
    ...(seen ? [kv("Last seen", ago(seen))] : []),
    kv("Version", settings.version || ""),
  ] : [
    kv("State", connected ? "Online" : "Reaching…"),
    kv("Mood", connected ? mind?.mood || "" : ""),
    kv("Senses", devs || (connected ? "None" : "")),
    kv("Voice", h.tts ? (h.tts.elevenlabs ? "Natural" : "Core") : ""),
    kv("Awake for", up ? (up > 86400 ? `${Math.floor(up / 86400)} d ${Math.floor(up / 3600) % 24} h` : `${Math.floor(up / 3600)} h ${Math.floor(up / 60) % 60} min`) : ""),
    kv("Version", settings.version || ""),
  ]));
  if (away) about.append(el("div", "note-line", "Sunday’s own settings come back when the Core does."));
  // What Sunday pays attention to on its own, as it stands: each pursuit's pull, which the owner's
  // reactions and what it keeps finding move over time.
  const attention = el("div", "card-group");
  const pulls = Object.entries(mind?.attention || {}).filter(([k]) => ATTENTION[k]);
  if (pulls.length) {
    const top = Math.max(...pulls.map(([, v]) => v), 1);
    attention.append(group("Its attention", pulls.sort((a, b) => b[1] - a[1]).map(([k, v]) => {
      const row = el("div", "kv meter");
      const bar = el("span", "meter-bar");
      const fill = el("i");
      fill.style.width = `${Math.max(6, Math.round((v / top) * 100))}%`;
      bar.append(fill);
      row.append(el("span", "k", ATTENTION[k]), bar);
      return row;
    })), el("div", "note-line", "Shifts with what it keeps finding and how you react to its thoughts."));
  }
  const quit = el("div", "card-group");
  const q = button("pillbtn");
  q.innerHTML = icon("power", "sm");
  q.append(document.createTextNode("Quit on this computer"));
  q.addEventListener("click", () => api.quit());
  quit.append(q);
  box.append(...(away ? [mac, about, quit] : [mac, voice, talking, about, attention, quit]));
  scroller.scrollTop = scroll;
}
