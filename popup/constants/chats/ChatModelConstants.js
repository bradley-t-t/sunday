// The models a chat can be answered by, the first one when none is named. It is the one list: the Core
// and the desktop apps read it here, and the iPhone gets it with the chats.

const MODELS = [
  { id: "sunday", name: "Sunday", detail: "Local model on the PC", local: true },
  { id: "claude-fable-5-2", name: "Claude Fable 5.2", detail: "For the hardest problems", local: false },
  { id: "opus", name: "Claude Opus", detail: "For complex work", local: false },
  { id: "claude-sonnet-5-5", name: "Claude Sonnet 5.5", detail: "For most tasks", local: false },
  { id: "claude-haiku-5-5", name: "Claude Haiku 5.5", detail: "For quick questions", local: false },
];

// Claude Code takes "opus" as the newest Opus, so a chat saved under a numbered one moves to it.
const modelOf = (id) => MODELS.find((m) => m.id === String(id || "").replace(/^claude-opus-.*/, "opus")) || MODELS[0];

// The one that decides, before a Claude model answers, whether the message asks for a change.
const GATE = modelOf("claude-haiku-5-5").id;

module.exports = { MODELS, modelOf, GATE };
