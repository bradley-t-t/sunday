// Claude Code on this computer, and the owner's sign-in to Claude that it answers with.

const fs = require("fs");
const os = require("os");
const path = require("path");

const HOME = os.homedir();
const SIGN_IN = path.join(HOME, ".claude", "config", "machine.env");
const CLAUDE = (process.platform === "win32"
  ? [path.join(HOME, ".local", "bin", "claude.exe")]
  : [path.join(HOME, ".local", "bin", "claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]).find((p) => fs.existsSync(p)) || "claude";

// The owner's Claude sign-in, "" when this computer has none. It is read for each use, given to that
// one run of Claude Code and kept nowhere else.
function signIn() {
  try { return /^CLAUDE_CODE_OAUTH_TOKEN=["']?([^\s"']+)/m.exec(fs.readFileSync(SIGN_IN, "utf8"))?.[1] || ""; } catch (_) { return ""; }
}

// This program's environment without what another Claude Code left in it, which would send a reply
// somewhere else or change its tools.
const ownEnv = () => Object.fromEntries(Object.entries(process.env).filter(([name]) => !/^(CLAUDE|ANTHROPIC)/i.test(name)));

module.exports = { CLAUDE, signIn, ownEnv };
