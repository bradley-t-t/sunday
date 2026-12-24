// Sunday written to instead of spoken to, as a local model on the PC or as Claude (ChatModelConstants.js).
// The Mac and Windows run this for what is written on them (ChatHostService.js), and the Core for the
// iPhone (ChatCommandService.js). Each message runs Claude Code headless on the computer this file runs
// on, which gives the model Claude Code's tools (shell, files, edits, search, the web).
// The local model is served by llama.cpp on the PC (127.0.0.1:10100). Windows on the PC reaches it
// directly; anything else reaches it through an SSH tunnel to the PC. When nothing answers, the
// engine runs `serve-model.cmd` there itself. Claude needs nothing of the PC's: it answers through the
// owner's long-lived sign-in in ~/.claude/config/machine.env, which each computer has.

const { spawn, execFile } = require("child_process");
const fs = require("fs");
const path = require("path");
const { isWindows, PLACE, GATE_MS, GATE_LINES, GATE_LINE_MAX } = require("../../constants/chats/ChatConstants.js");
const { STALLED, RETRIES, refused, NUDGE } = require("../../utils/chats/RefusalUtility.js");
const { stepLabel } = require("../../utils/chats/StepLabelUtility.js");
const { slipOf, ASIDE, SLIP_FIX } = require("../../utils/chats/StoryUtility.js");
const chatLocalModel = require("./ChatLocalModelService.js");
const { modelOf, GATE } = require("../../constants/chats/ChatModelConstants.js");
const chatPrivateHome = require("./ChatPrivateHomeService.js");
const { PROMPT, CLAUDE_PROMPT, LOCAL_HELP, CHANGE_GATE, ROLEPLAY, ROLEPLAY_GATE, withFound, withLines } = require("./ChatPromptService.js");
const { search } = require("./ChatSearchService.js");
const { CLAUDE, signIn, ownEnv } = require("./ChatSignInService.js");
const chatStore = require("./ChatStoreService.js");
const { follow } = require("./ChatStreamService.js");
const { CHANGES, READS, toolServers } = require("./ChatToolService.js");

// The local model hands a message to Claude when it is beyond it: by calling ask_claude
// (ChatSearchService.js), by failing or going in circles, by being unreachable, or by answering with a
// question back or a "can't" in place of the work. Claude then answers the same message from the start,
// in the same reply. A private chat stays on the local model, whatever happens.
const HELPER = "claude-opus-5-5";
const FROM_MEMORY = "Private chats don't search the web, so this is from memory and may be out of date.";

// The model that answers in a chat when `id` is asked for. A private chat stays on the owner's own
// computers, so only the local model answers there.
const modelIn = (chat, id) => modelOf(chat.private ? "" : id);

// An answer before its first word, by the model with that id.
const answerLine = (model, place = PLACE) => ({ who: "sunday", text: "", steps: [], files: [], place, model });

// dataDir holds the chats and the work on them; key opens the private ones; tunnelPort is this end of the tunnel,
// any free one when it isn't given; onStatus hears "waking" while the model is being started.
module.exports = function chatEngine({ dataDir, key = "", tunnelPort = 0, onStatus = () => {} }) {
  const store = chatStore(dataDir, key);
  const { wake, reachable, localGate, queryFor, modelEnv, served, close: closeModel } = chatLocalModel({ tunnelPort, onStatus });
  const { privateHome, remove, sweep, removeAll } = chatPrivateHome();

  // Claude Code's working folder, kept apart from the owner's own: started in the home folder, it
  // would read ~/.claude/settings.json as that folder's project settings and run every one of the
  // owner's hooks.
  const workspace = (chat, home) => {
    const dir = path.join(home || store.work(chat.id), "files");
    fs.mkdirSync(dir, { recursive: true });
    return dir;
  };

  // The session that carries `chat`, when it was written here, by the same kind of model (local or
  // Claude), holds every line before this one and Claude Code still has it (it clears them after a month).
  function sessionOf({ session, lines }, config, { local }) {
    if (session?.place !== PLACE || session.lines !== lines.length || modelOf(session.model).local !== local) return "";
    const projects = path.join(config, "projects");
    try { return fs.readdirSync(projects).some((p) => fs.existsSync(path.join(projects, p, `${session.id}.jsonl`))) ? session.id : ""; } catch (_) { return ""; }
  }

  // Answers `text` in `chat` with the model asked for, adding both lines to it. `save` is called with the question in it, and
  // again with the answer. Returns { answer, done, stop }: done resolves to what went wrong, "" when
  // nothing did or the reply was stopped.
  function reply({ chat, text, model, save = () => {}, on = {} }) {
    const before = { session: chat.session, lines: [...chat.lines] };
    // A message the roleplay gate reads as part of a roleplay, with the lines before it, gets RoleplayPrompt.txt,
    // no tools, no change gate and no search.
    let play = false;
    let { id, local } = modelIn(chat, model);
    let handOff = "";               // why the local model handed the message to Claude
    let pushed = 0;                 // times the local model refused, each asked again with NUDGE
    const answer = answerLine(id);
    chat.model = id;
    chat.lines.push({ who: "you", text }, answer);
    let session = "";
    let proc = null, stopped = false, home = "", quit;
    const tellStep = (step) => { answer.steps.push(step); on.step?.(step); };
    const halted = new Promise((resolve) => { quit = () => resolve(""); });   // stopped before Claude Code began

    // Claude's answer to a gate's question. Stopping the reply ends these too.
    const gates = new Set();
    const claudeGate = (gate, question, how) => new Promise((resolve) => {
      const p = execFile(CLAUDE, ["-p", "--setting-sources", "user", "--strict-mcp-config", "--tools", "", "--no-session-persistence",
        "--system-prompt", gate, "--model", GATE], { ...how, timeout: GATE_MS }, (e, said) => { gates.delete(p); resolve(e ? "" : said); });
      gates.add(p);
      p.stdin.on("error", () => {});
      p.stdin.end(question);
    });
    const askGate = (gate, question, how) => (local ? localGate(gate, question, 4) : claudeGate(gate, question, how));

    async function run() {
      const awake = await wake(id);
      if (stopped) return "";
      if (!awake) return "unreachable";
      const token = local ? "" : signIn();
      if (!local && !token) return "signedOut";
      onStatus("ready");
      if (chat.private) home = privateHome();
      const config = home || path.join(store.work(chat.id), "agent");
      const how = {
        cwd: workspace(chat, home),
        windowsHide: true,
        env: {
          ...ownEnv(),
          PATH: [process.env.PATH, isWindows ? "" : "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"].filter(Boolean).join(path.delimiter),
          CLAUDE_CONFIG_DIR: config,
          ...(home ? { CLAUDE_CODE_TMPDIR: home } : {}),
          ...modelEnv(token),
          CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
          // Its memory tells the model to keep what it learns in files, and to look for answers there.
          CLAUDE_CODE_DISABLE_AUTO_MEMORY: "1",
          // Otherwise it clones its plugin catalog into each new folder, and Windows won't delete a
          // private one while git has a file open there.
          CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL: "1",
          DISABLE_AUTOUPDATER: "1",
        },
      };
      // Whether the message asks for something on a computer to change. Anything but a clear yes is no. A private
      // chat changes nothing: a file it wrote would lie outside the vault.
      const question = `Last message:\n${text}`;
      // Whether it is part of a roleplay, read with the lines before it, asked at the same time. Anything but a clear yes is no.
      const said = before.lines.slice(-GATE_LINES).filter((l) => l.text).map((l) => `${l.who === "you" ? "Person" : "Assistant"}: ${l.text.slice(0, GATE_LINE_MAX)}`).join("\n");
      const [story, changing] = await Promise.all([
        askGate(ROLEPLAY_GATE, `${said ? `Earlier messages:\n${said}\n` : ""}${question}`, how),
        askGate(CHANGE_GATE, question, how),
      ]);
      play = /^\W*story\b/i.test(story);
      const change = !play && !home && /^\W*yes\b/i.test(changing);
      if (stopped) return "";
      let asked = text;
      const slip = play && before.lines.findLast((l) => l.who !== "you")?.slip;
      if (slip) asked = `[${SLIP_FIX[slip]}]\n\n${asked}`;
      if (pushed) asked = `[${NUDGE}]\n\n${asked}`;
      const query = local && !play ? await queryFor(before.lines, text) : "";
      if (stopped) return "";
      const isBare = play || !!(query && home && !change);      // nothing to look in, so it gets no tools to try
      if (query && home) { answer.text = FROM_MEMORY; on.token?.(FROM_MEMORY); }
      else if (query) {
        tellStep(stepLabel("WebSearch", { query }));
        asked = withFound(query, (await search(query, config, (p) => { proc = p; })).text, text);
        if (stopped) return "";
      }
      const resumed = home ? "" : sessionOf(before, config, { local });
      // Every model gets its prompt in place of Claude Code's own. Told it is both, Claude opens with who is
      // speaking, and the local model takes Claude Code's coding-assistant rules over Sunday's and refuses
      // ordinary asks (a story, a joke) its own decensoring would answer.
      const args = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        "--setting-sources", "user", "--model", local ? served() : id,
        ...(play ? ["--system-prompt", ROLEPLAY] : local ? ["--system-prompt", isBare || home ? PROMPT : PROMPT + LOCAL_HELP] : ["--system-prompt", CLAUDE_PROMPT]),
        ...(change ? CHANGES : READS), ...(local ? ["WebSearch"] : []),    // the last of these is the list of tools it doesn't get
        "--strict-mcp-config"];
      if (isBare) args.push("--tools", "");
      else args.push("--mcp-config", toolServers(local, config, !!home));
      if (home) args.push("--no-session-persistence");
      else if (resumed) args.push("--resume", resumed);
      proc = spawn(CLAUDE, args, { ...how, stdio: ["pipe", "pipe", "pipe"] });
      proc.stdin.on("error", () => {});
      proc.stdin.end(resumed ? asked : withLines(before.lines, asked, play));
      return follow({
        proc, answer, on, local, home, tellStep, reachable, isStopped: () => stopped,
        onSession: (started) => { session = started; }, onHandOff: (why) => { handOff = why; },
      });
    }

    save();
    const attempt = () => Promise.race([run(), halted]).catch((e) => { console.warn("the reply failed", e.message); return "failed"; });
    // The local model's message, handed to Claude when it is beyond it (HELPER). Claude starts the message
    // over, so the local model's words are taken back and its steps stay as what it tried.
    const helped = async (trouble) => {
      // A refusal from the local model is asked again on it, up to RETRIES times, in private chats too.
      if (local && !trouble && !stopped && pushed < RETRIES && refused(answer.text)) {
        pushed += 1;
        console.warn(`the local model refused a message, so it is asked again (${pushed} of ${RETRIES})`);
        answer.text = "";
        on.answer?.("");
        proc = null;
        return attempt().then(helped);
      }
      const why = trouble === "handoff" ? `it asked: ${handOff}`
        : ["failed", "unreachable"].includes(trouble) ? `its reply ${trouble === "failed" ? "failed" : "found the PC unreachable"}`
        : !trouble && !play && STALLED.test(answer.text) ? "it answered with a question or a can't in place of the work" : "";
      if (!local || home || stopped || !why) return trouble;
      console.warn(`the local model handed a message to Claude, since ${why}`);
      ({ id, local } = modelOf(HELPER));
      answer.model = id;
      answer.text = "";
      on.answer?.("");
      tellStep("Handed this to Claude");
      proc = null;
      handOff = "";
      return attempt();
    };
    const done = attempt().then(helped).then(async (trouble) => {
      if (trouble) answer.trouble = trouble;
      const slip = play && !trouble && !stopped && !ASIDE.test(text) && slipOf(before.lines, answer.text);
      if (slip) {
        answer.slip = slip;
        console.warn(`a roleplay reply ${slip === "spoke" ? "spoke for his character" : "left the story"}, so the next turn is told to put it right`);
      }
      // One cut short doesn't hold the answer as it was left, so the lines are sent next time.
      chat.session = session && !stopped && !trouble ? { place: PLACE, id: session, lines: chat.lines.length, model: id } : null;
      save();
      if (home) await remove(home);
      return trouble;
    });
    return { answer, done, stop: () => { stopped = true; for (const g of gates) g.kill(); if (proc) proc.kill(); else quit(); } };
  }

  // Closes the way to the model, and leaves no private reply's folder behind.
  function close() {
    closeModel();
    removeAll();
  }

  return { store, wake, reply, close, sweep };
};

module.exports.PLACE = PLACE;
module.exports.modelIn = modelIn;
module.exports.answerLine = answerLine;
