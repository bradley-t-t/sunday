// A model sometimes writes a tool call out as text ("<monitor command=... />") instead of making it.
// Nothing ran, and the markup is nothing the owner should read, so it is taken out of the answer. Only a
// call that opens a line counts, and never one inside a code block, which is code the owner asked to see.

const WRAPPERS = ["function_calls", "antml:function_calls", "invoke", "antml:invoke", "tool_call", "tool_use"];
// Claude Code's own tools. A run also names the ones it has, but a call is often written out because
// the tool it names isn't there.
const TOOLS = ["Agent", "Bash", "BashOutput", "Edit", "Glob", "Grep", "KillShell", "Monitor", "NotebookEdit", "PowerShell",
  "Read", "Skill", "Task", "TaskCreate", "TaskOutput", "TaskStop", "TaskUpdate", "TodoWrite", "ToolSearch", "WebFetch", "WebSearch", "Write"];
const OPENING = /^<([\w:.-]*)/;

// Where the tag at the start of `s` ends, past any ">" inside its quotes; -1 when it hasn't yet.
function tagEnd(s) {
  let quote = "";
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (quote) { if (c === quote) quote = ""; }
    else if (c === '"' || c === "'") quote = c;
    else if (c === ">") return i + 1;
  }
  return -1;
}

// Takes an answer's text as it streams. push gives back what may be shown so far, keeping back only what
// could still turn out to be a call; end gives the rest. dropped says whether a call was taken out.
function callStripper(tools = []) {
  const named = new Set([...TOOLS, ...tools].map((n) => n.toLowerCase()));
  const names = [...WRAPPERS, ...named];
  let held = "", isLineStart = true, fence = "", isAfterCall = false;
  const strip = { push, end, dropped: false };

  // How much of `s`, which opens a line with "<", is a call: 0 for none, -1 when more text decides it.
  function callLength(s, isOver) {
    const name = OPENING.exec(s)[1].toLowerCase();
    const isWrapper = WRAPPERS.includes(name);
    const tagOpen = name.length + 1;
    if (s.length === tagOpen) return !isOver && names.some((n) => n.startsWith(name)) ? -1 : 0;
    if (!isWrapper && !named.has(name)) return 0;
    // A tool's name alone in a tag is too plain a word to go by: a call also says what to do.
    if (!isWrapper) {
      const rest = s.slice(tagOpen);
      if (!/^\s+[\w-]+\s*=\s*["']/.test(rest)) return !isOver && /^\s+([\w-]+\s*(=\s*)?)?$/.test(rest) ? -1 : 0;
    }
    const opened = tagEnd(s);
    if (opened < 0) return isOver ? s.length : -1;
    if (s[opened - 2] === "/") return opened;
    const close = `</${name}>`;
    const at = s.toLowerCase().indexOf(close, opened);
    if (at >= 0) return at + close.length;
    return isOver ? opened : -1;         // one never closed takes only its own tag, not the answer after it
  }

  function read(isOver) {
    let out = "";
    const pass = (n) => { out += held.slice(0, n); held = held.slice(n); };
    while (held) {
      if (isAfterCall) {                 // the blank space a call leaves goes with it
        held = held.trimStart();
        if (!held) break;
        isAfterCall = false;
      }
      if (!isLineStart) {
        const line = held.indexOf("\n");
        isLineStart = line >= 0;
        pass(line >= 0 ? line + 1 : held.length);
        continue;
      }
      const indent = /^[ \t]*/.exec(held)[0].length;
      const s = held.slice(indent);
      if (!s && !isOver) break;
      const marks = /^(`+|~+)/.exec(s)?.[0] || "";
      if (marks) {
        if (marks === s && !isOver) break;
        if (!fence && marks.length >= 3) fence = marks;
        else if (fence && marks[0] === fence[0] && marks.length >= fence.length) fence = "";
      } else if (!fence && s[0] === "<") {
        const n = callLength(s, isOver);
        if (n < 0) break;
        if (n) {
          strip.dropped = isAfterCall = true;
          held = s.slice(n);
          continue;
        }
      }
      isLineStart = s[0] === "\n";
      pass(indent + (isLineStart ? 1 : Math.max(marks.length, s ? 1 : 0)));
    }
    return out;
  }

  function push(t) { held += t; return read(false); }
  function end() { return read(true); }
  return strip;
}

module.exports = { callStripper };
