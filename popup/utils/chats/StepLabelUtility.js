const path = require("path");

// What a step did, in a few words: the tool and the thing it worked on.
function stepLabel(name, input = {}) {
  const file = (p) => (p ? path.basename(String(p)) : "");
  const clip = (t, n = 80) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "\u2026" : s; };
  switch (name) {
    case "Bash": case "PowerShell": return input.description ? clip(input.description) : `Ran ${clip(input.command)}`;
    case "Read": return `Read ${file(input.file_path)}`;
    case "Write": return `Wrote ${file(input.file_path)}`;
    case "Edit": case "MultiEdit": return `Edited ${file(input.file_path)}`;
    case "Grep": return `Searched for ${clip(input.pattern, 50)}`;
    case "Glob": return `Looked for ${clip(input.pattern, 50)}`;
    case "WebFetch": return `Opened ${clip(input.url, 60)}`;
    case "WebSearch": case "mcp__web__search": return `Searched the web for ${clip(input.query, 50)}`;
    case "TodoWrite": case "TaskCreate": case "TaskUpdate": return "Planned the steps";
    case "Task": case "Agent": return `Worked on ${clip(input.description, 50)}`;
    default: {
      const said = name.replace(/^mcp__[^_]+__/, "").replace(/_/g, " ");
      return input.device ? `${said[0].toUpperCase()}${said.slice(1)}, ${clip(input.device, 40)}` : said;
    }
  }
}

module.exports = { stepLabel };
