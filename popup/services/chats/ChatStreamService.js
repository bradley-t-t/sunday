// What Claude Code says while it writes a reply, read line by line into the answer: its words, steps and files.

const { stepLabel } = require("../../utils/chats/StepLabelUtility.js");
const { callStripper } = require("../../utils/chats/ChatMarkupUtility.js");
const { HELP } = require("./ChatSearchService.js");

const ASK_CLAUDE = `mcp__web__${HELP.name}`;
const SAME_STEP_MAX = 4;           // the same step this many times in a row is a model going in circles ...
const STEPS_MAX = 100;             // ... and so is a reply this long. Either ends it.
// What Claude Code says is wrong, as the chat's own troubles. Any other error is "failed".
const REFUSALS = { authentication_failed: "signedOut", rate_limit: "limit", billing_error: "limit" };

// Resolves to what went wrong once Claude Code (`proc`) has ended, "handoff" when the local model asked for
// Claude, "" when nothing did. onSession hears the session's id, onHandOff why Claude was asked for.
function follow({ proc, answer, on, local, home, tellStep, isStopped, reachable, onSession, onHandOff }) {
  let buf = "", errored = false, log = "", lastStep = "", same = 0, refusal = "failed", isPlanLimit = false, handOff = "";
  let confirmed = answer.text, coming = "", isNewBlock = false;     // the text Claude Code stands by, and what has streamed since
  let tools = [], calls = callStripper(), isCallDropped = false;    // a tool call written out as text is never shown
  const writes = new Map();    // a write under way, by its tool call, until it is known to have worked
  const say = (t) => { answer.text += t; on.token?.(t); };
  // Starts a piece of text. One that was cut off before it was confirmed is asked for again, so it
  // is taken back once the new one has something to show.
  const startText = () => {
    if (coming.trim()) { answer.text = confirmed; on.answer?.(confirmed); }
    coming = "";
    if (answer.text) say("\n\n");
  };
  const stream = (piece) => {
    const t = calls.push(piece);
    if (!t) return;
    if (isNewBlock) startText();
    isNewBlock = false;
    coming += t;
    say(t);
  };
  // The whole of a piece, which streamed before it, in part, or not at all.
  const confirm = (whole) => {
    const strip = callStripper(tools);
    const t = strip.push(whole) + strip.end();
    if (strip.dropped) { isCallDropped = true; console.warn("a tool call written as text was taken out of the reply"); }
    if (!t.trim()) return;
    if (coming.trim() !== t.trim()) {
      if (!coming || !t.startsWith(coming)) startText();
      say(t.slice(coming.length));
    }
    confirmed = answer.text;
    coming = "";
  };
  const handle = (e) => {
    if (errored) return;
    if (!home && e.session_id && e.type === "result") onSession(e.session_id);
    if (e.type === "system" && e.subtype === "init") tools = e.tools || [];
    if (e.type === "rate_limit_event") isPlanLimit = !!e.rate_limit_info?.rateLimitType;
    else if (e.type === "stream_event" && !e.parent_tool_use_id) {
      const ev = e.event;
      if (ev.type === "content_block_start" && ev.content_block?.type === "text") { isNewBlock = true; calls = callStripper(tools); }
      if (ev.type === "content_block_delta" && ev.delta?.type === "text_delta") stream(ev.delta.text);
    } else if (e.type === "assistant") {
      // A short hold-up at the server is a rate_limit too, but names no limit of the plan's.
      if (e.error) refusal = e.error === "rate_limit" && !isPlanLimit ? "failed" : REFUSALS[e.error] || "failed";
      for (const c of e.message?.content || []) {
        if (c.type === "text" && !e.error && !e.parent_tool_use_id) confirm(c.text);
        if (c.type !== "tool_use") continue;
        if (local && !home && c.name === ASK_CLAUDE) { handOff = String(c.input?.why || "asked for help"); onHandOff(handOff); proc.kill(); return; }
        const key = `${c.name} ${JSON.stringify(c.input)}`;
        same = key === lastStep ? same + 1 : 1;
        lastStep = key;
        if (same >= SAME_STEP_MAX || answer.steps.length >= STEPS_MAX) { errored = true; proc.kill(); return; }
        tellStep(home && c.name === "mcp__web__search" ? "Private chats don't search the web" : stepLabel(c.name, c.input));
        if (["Write", "Edit", "NotebookEdit"].includes(c.name)) writes.set(c.id, c.input?.file_path || c.input?.notebook_path);
      }
    } else if (e.type === "user") {
      for (const c of Array.isArray(e.message?.content) ? e.message.content : []) {
        const file = c.type === "tool_result" && !c.is_error && writes.get(c.tool_use_id);
        if (!file || answer.files.includes(file)) continue;
        answer.files.push(file);
        on.file?.(file);
      }
    } else if (e.type === "result") errored = !!e.is_error;
  };
  proc.stdout.on("data", (d) => {
    buf += d.toString();
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line.startsWith("{")) continue;
      try { handle(JSON.parse(line)); } catch (_) {}
    }
  });
  proc.stdout.setEncoding("utf8");
  proc.stderr.on("data", (d) => { log = (log + d.toString()).slice(-2000); });
  proc.on("error", (e) => { console.warn("starting Claude Code failed", e.message); });
  return new Promise((resolve) => proc.on("close", async (code) => {
    // Claude Code stopped on purpose exits with a code of its own, which is no failure.
    // A reply that was nothing but a call that never ran answered nothing.
    if (handOff && !isStopped()) return resolve("handoff");
    if (isStopped() || code === 0 && !errored) return resolve(!isStopped() && isCallDropped && !answer.text.trim() ? "failed" : "");
    console.warn("the reply failed", code, home ? "" : log.trim());
    if (!local) return resolve(refusal);
    resolve((await reachable()) ? "failed" : "unreachable");
  }));
}

module.exports = { follow };
