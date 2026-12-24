// The local model's tools that lean on Claude. Its web search: Claude Code's own runs on Anthropic's
// servers, which the local model's server can't ask, so Claude Haiku does each search here with the owner's sign-in. It is
// sent the query and nothing else of the chat. And ask_claude, which hands the message to Claude: the
// engine sees the call, ends the local model's reply and has Claude answer in its place
// (ChatEngineService.js), so the tool itself only says so. The engine calls search() for a message that
// needs one, and gives the model this file as an MCP server, over stdin and stdout:
//
//   node ChatSearchService.js <Claude Code's config folder for the reply> [private]
//
// In a private chat nothing is sent, and the model is told so.

const { execFile } = require("child_process");
const readline = require("readline");
const { CLAUDE, signIn, ownEnv } = require("./ChatSignInService.js");
const { GATE } = require("../../constants/chats/ChatModelConstants.js");

const SEARCH_MS = 120000;
const RESULT_MAX = 12000;          // characters, which the local model can still read beside the chat
const PROMPT = `You are a web search tool. Search the web for the query you are given, more than once if the first results miss it. Then report what you found as a plain list, the most useful first, at most 8 entries. Each entry has the page's title, its full URL, its date when known, and one to three sentences with the facts in it that answer the query. Report only what the results say. Write nothing before or after the list. When nothing was found, say so.`;
const TOOL = {
  name: "search",
  description: "Searches the web and returns what it found: titles, URLs, dates and the facts on each page. Use it for news, weather, prices, anything recent and anything you don't know.",
  inputSchema: { type: "object", properties: { query: { type: "string", description: "What to search for" } }, required: ["query"] },
  annotations: { readOnlyHint: true, openWorldHint: true },
};
const HELP = {
  name: "ask_claude",
  description: "Hands this message to Claude, a stronger model with more tools, who answers it in your place. Call it, instead of asking him what he means or saying you can't, when the task is beyond you: you don't know how to do it, you would need a tool or access you don't have, it needs several steps across his machines or his work, or your tries keep failing.",
  inputSchema: { type: "object", properties: { why: { type: "string", description: "In a sentence, what you couldn't do" } }, required: ["why"] },
  annotations: { readOnlyHint: true, openWorldHint: false },
};

// What the web has on `query`, as { text, isError }. `onStart` hears the process doing it.
function search(query, config, onStart = () => {}) {
  const token = signIn();
  if (!token) return Promise.resolve({ text: "The web search didn't run: this computer has no Claude sign-in.", isError: true });
  return new Promise((resolve) => {
    const proc = execFile(CLAUDE, ["-p", "--setting-sources", "user", "--strict-mcp-config", "--tools", "WebSearch", "--allowedTools", "WebSearch",
      "--no-session-persistence", "--system-prompt", PROMPT, "--model", GATE], {
      timeout: SEARCH_MS,
      windowsHide: true,
      env: { ...ownEnv(), CLAUDE_CONFIG_DIR: config, CLAUDE_CODE_OAUTH_TOKEN: token, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1", DISABLE_AUTOUPDATER: "1" },
    }, (e, said) => {
      const text = e ? "" : said.trim().slice(0, RESULT_MAX);
      resolve({ text: text || "The web search failed, so nothing was found out.", isError: !text });
    });
    proc.stdin.on("error", () => {});
    proc.stdin.end(`Query: ${query}`);
    onStart(proc);
  });
}

function serve([config, isPrivate]) {
  const tell = ({ text, isError = false }) => ({ content: [{ type: "text", text }], isError });
  async function call(name, args = {}) {
    if (name === HELP.name) {
      return isPrivate ? tell({ text: "Private chats stay on your own computers, so Claude can't take this one. Answer it yourself as well as you can.", isError: true })
        : tell({ text: "Handed to Claude." });
    }
    const query = String(args.query || "").trim();
    if (isPrivate) return tell({ text: "Private chats don't search the web, so that what is asked in them stays on your own computers. Nothing was searched.", isError: true });
    return tell(query ? await search(query, config) : { text: "The web search needs a query.", isError: true });
  }
  async function answer({ method, params }) {
    switch (method) {
      case "initialize": return { protocolVersion: params.protocolVersion, capabilities: { tools: {} }, serverInfo: { name: "web", version: "1.0.0" } };
      case "tools/list": return { tools: [TOOL, HELP] };
      case "tools/call": return call(params.name, params.arguments);
      case "ping": return {};
      default: throw new Error(`no method ${method}`);
    }
  }
  readline.createInterface({ input: process.stdin }).on("line", async (line) => {
    let asked;
    try { asked = JSON.parse(line); } catch (_) { return; }
    if (asked.id === undefined) return;        // a notice, which wants no answer
    const said = await answer(asked).then((result) => ({ result }), (e) => ({ error: { code: -32601, message: e.message } }));
    process.stdout.write(`${JSON.stringify({ jsonrpc: "2.0", id: asked.id, ...said })}\n`);
  }).on("close", () => process.exit(0));
}

if (require.main === module) serve(process.argv.slice(2));
module.exports = { search, HELP };
