// What the parts of the chat engine share: which computer this is, and how much a gate is given.

const isWindows = process.platform === "win32";
// Which computer this is, kept with what is written on it: a file or a session is found only there.
const PLACE = { win32: "pc", darwin: "mac" }[process.platform] || "core";
const GATE_MS = 120000;            // how long a gate may take
const GATE_LINES = 4, GATE_LINE_MAX = 600;   // how much of the chat the search gate reads

module.exports = { isWindows, PLACE, GATE_MS, GATE_LINES, GATE_LINE_MAX };
