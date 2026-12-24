// The tools Claude Code has for a reply: all of them for a message that asks for a change, the ones that only read for any other.

const os = require("os");
const path = require("path");
const { PLACE } = require("../../constants/chats/ChatConstants.js");
const { deviceServer } = require("./ChatDeviceService.js");
const { ROUTINES } = require("./ChatPromptService.js");

const READ_DB = "sqlite3 -readonly -safe";
// A message that asks for a change gets every tool. Any other gets Claude Code's default mode with
// the writing tools gone: nobody is there to approve, so a command that isn't read-only is refused.
const CHANGES = ["--permission-mode", "bypassPermissions", "--disallowedTools", "Skill"];
const READS = ["--permission-mode", "default", "--add-dir", os.homedir(),
  "--allowedTools", "Read", "Grep", "Glob", "WebFetch", "WebSearch", "mcp__web__search", "mcp__devices", "Bash(ping:*)",
  `Bash(${ROUTINES})`, `PowerShell(${ROUTINES})`,
  // The Mac mini's texts and contacts, read with sqlite3 in its read-only, no-shell mode.
  ...["Bash", "PowerShell"].flatMap((t) => [`${t}(${READ_DB}:*)`, `${t}(ssh trenton-mini ${READ_DB}:*)`]),
  "--disallowedTools", "Skill", "Write", "Edit", "NotebookEdit", "Workflow", "Agent", "Task", "EnterWorktree", "CronCreate"];
// The tools a reply gets beside Claude Code's own: the house's devices for every model (ChatDeviceService.js),
// and for the local model a web search in place of Claude Code's (ChatSearchService.js). In a private chat the
// search turns every query down, since one sends the query to Claude.
const toolServers = (local, config, isPrivate) => JSON.stringify({ mcpServers: {
  devices: deviceServer(PLACE),
  ...(local ? { web: {
    command: process.execPath,
    args: [path.join(__dirname, "ChatSearchService.js"), config, ...(isPrivate ? ["private"] : [])],
    env: { ELECTRON_RUN_AS_NODE: "1" },        // the desktop app's own program runs it, as Node
  } } : {}),
} });

module.exports = { CHANGES, READS, toolServers };
