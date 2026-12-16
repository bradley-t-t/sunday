// node popup/services/chats/__tests__/ChatMarkupService.test.js
const assert = require("assert");
const { callStripper } = require("../ChatMarkupService.js");

const LEAK = `<monitor description="search for routine definitions in house files" command="find /home/sunday -maxdepth 3 -name '*.json' -o -name '*.yml' 2>/dev/null" timeout="10000"/>`;
const same = (t) => [t, t];
const CASES = {
  "the call from the chat": [`${LEAK}\n\n**They're fine.**`, "**They're fine.**"],
  "a call between two lines": [`Looking.\n\n${LEAK}\nDone.`, "Looking.\n\nDone."],
  "nothing but a call": [LEAK, ""],
  "a call with a body": ['<Bash command="ls">\nx\n</Bash>\nHere.', "Here."],
  "wrapped calls": ['<function_calls>\n<invoke name="Bash"><parameter name="command">ls</parameter></invoke>\n</function_calls>\nHere.', "Here."],
  "two calls": [`${LEAK}\n${LEAK}\nHere.`, "Here."],
  "a call cut off": ['Looking.\n<monitor command="find /', "Looking.\n"],
  "an unclosed call keeps the answer": ['<Bash command="ls">\nHere.', "Here."],
  "one in a code block": same(`Write it so:\n\n\`\`\`xml\n${LEAK}\n\`\`\`\nThen run it.`),
  "one in a sentence": same(`The line was ${LEAK} and it never ran.`),
  "other tags": same('<div class="a">\n<b>x</b>\n<task>y</task>\n</div>\n< 5 and <'),
  "a tool's name alone": same("<read"),
  "code and lists": same("`a`\n- b\n  - c\n\n~~~\n<invoke>\n~~~\n    d\n``"),
};

for (const [name, [given, wanted]] of Object.entries(CASES)) {
  for (const size of [1, 3, 7, given.length]) {
    const strip = callStripper();
    let said = "";
    for (let i = 0; i < given.length; i += size) said += strip.push(given.slice(i, i + size));
    assert.ok(wanted.startsWith(said), `${name}, ${size} at a time, showed ${JSON.stringify(said)}`);
    said += strip.end();
    assert.strictEqual(said, wanted, `${name}, ${size} at a time`);
    assert.strictEqual(strip.dropped, given !== wanted, name);
  }
}
const own = callStripper(["mcp__devices__turn_on"]);
assert.strictEqual(own.push('<mcp__devices__turn_on device="tv"/>\nOn.') + own.end(), "On.");
console.log(`ok: ${Object.keys(CASES).length + 1} cases`);
