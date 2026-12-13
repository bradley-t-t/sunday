// Reads the markdown a model writes into plain values the page draws. Nothing here makes HTML.

export type Inline =
  | { kind: "text"; text: string }
  | { kind: "code"; text: string }
  | { kind: "link"; address: string; parts: Inline[] }
  | { kind: "strong" | "em" | "strike"; parts: Inline[] }
  | { kind: "break" };

export type Align = "left" | "center" | "right";

export interface List { kind: "list"; start: number | null; items: Block[][] }
export interface Table { kind: "table"; aligns: Align[]; head: Inline[][]; rows: Inline[][][] }

export type Block =
  | { kind: "paragraph"; parts: Inline[] }
  | { kind: "heading"; level: number; parts: Inline[] }
  | { kind: "code"; language: string; text: string }
  | { kind: "quote"; blocks: Block[] }
  | { kind: "rule" }
  | List | Table;

// `text` read so far. The first `kept` blocks can't change any more, and neither can what `open` holds
// of the next one. Reading goes on at `from`.
export interface Reading { text: string; blocks: Block[]; kept: number; from: number; open?: Open }

// A list or a table whose first items or rows are settled. `base` and `mark` are the list's own indent
// and mark, which say what still belongs to it.
type Open = { block: List; base: number; mark: string } | { block: Table };

// `next` is the line after the block. `pieces` are the lines its items or rows start on, and `openAt`
// gives the block back with only what comes before one of them.
interface Read { block: Block; next: number; pieces?: number[]; openAt?: (piece: number) => Open }
interface Found extends Read { line: number }

// Deeper nesting than this is read as plain text, so a run of ">" can't exhaust the stack.
const DEEPEST = 8;

// Every pattern here takes time in step with the line's length, whatever the line holds. Two runs of
// spaces next to each other in a pattern would not.
const FENCE = /^ {0,3}(`{3,}|~{3,})/;
const HEADING = /^ {0,3}(#{1,6})\s/;
const RULE = /^ {0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$/;
const QUOTE = /^ {0,3}> ?/;
const ITEM = /^( *)([-*+]|\d{1,9}[.)])( +|$)/;
const DIVIDER = /^ {0,3}(?:\|\s*)?:?-+:?(?:\s*\|\s*:?-+:?)*(?:\s*\|)?$/;

const NOTHING: Reading = { text: "", blocks: [], kept: 0, from: 0 };

// Reads `text`, going on from an earlier reading when the text only grew.
export function readMarkdown(text: string, last: Reading = NOTHING): Reading {
  const before = text.slice(0, last.text.length) === last.text ? last : NOTHING;
  const raw = text.slice(before.from).split("\n");
  const found = blocksIn(raw.map((line) => line.replace(/\r$/, "").replace(/\t/g, "    ")), 0, before.open);
  // A block's first two lines decide what it is, and the last line may still be growing.
  const settled = raw.length - 3;
  let keep = 0;
  while (keep + 1 < found.length && found[keep + 1].line <= settled) keep++;
  const held = found[keep] as Found | undefined;
  const piece = held?.pieces?.findLastIndex((line) => line <= settled) ?? -1;
  const open = piece < 0 ? undefined : held!.openAt!(piece);
  const line = piece < 0 ? held?.line ?? 0 : held!.pieces![piece];
  let from = before.from;
  for (let i = 0; i < line; i++) from += raw[i].length + 1;
  return {
    text, from, open, kept: before.kept + keep,
    blocks: [...before.blocks.slice(0, before.kept), ...found.map((f) => f.block)],
  };
}

const isBlank = (line: string | undefined) => !line?.trim();
const isTable = (lines: string[], i: number) =>
  lines[i].includes("|") && i + 1 < lines.length && DIVIDER.test(lines[i + 1].trimEnd())
  && cells(lines[i]).length === cells(lines[i + 1]).length;
const starts = (lines: string[], i: number) =>
  !!fenceOf(lines[i]) || HEADING.test(lines[i]) || RULE.test(lines[i]) || QUOTE.test(lines[i])
  || ITEM.test(lines[i]) || isTable(lines, i);

function fenceOf(line: string): { fence: string; language: string } | null {
  const start = FENCE.exec(line);
  const rest = start ? line.slice(start[0].length) : "";
  return start && !rest.includes("`") ? { fence: start[1], language: /^\S*/.exec(rest.trimStart())![0] } : null;
}

function headingText(rest: string): string {
  const text = rest.trim();
  let end = text.length;
  while (text[end - 1] === "#") end--;
  return end && !/\s/.test(text[end - 1]) ? text : text.slice(0, end).trimEnd();
}

// `open` is the block that the first line goes on with.
function blocksIn(lines: string[], depth: number, open?: Open): Found[] {
  const found: Found[] = [];
  let i = 0;
  while (i < lines.length) {
    if (isBlank(lines[i])) { i++; continue; }
    const read = open && !found.length ? goOn(lines, open) : depth < DEEPEST ? blockAt(lines, i, depth) : paragraphAt(lines, i, depth);
    found.push({ ...read, line: i });
    i = read.next;
  }
  return found;
}

const goOn = (lines: string[], open: Open) => ("mark" in open ? listFrom(lines, 0, 0, open) : tableFrom(lines, 0, open.block));

function blockAt(lines: string[], i: number, depth: number): Read {
  const line = lines[i];
  const fence = fenceOf(line);
  if (fence) return codeAt(lines, i, fence.fence, fence.language);
  const heading = HEADING.exec(line);
  if (heading) return { block: { kind: "heading", level: heading[1].length, parts: readInline(headingText(line.slice(heading[0].length))) }, next: i + 1 };
  if (RULE.test(line)) return { block: { kind: "rule" }, next: i + 1 };
  if (QUOTE.test(line)) {
    const inner: string[] = [];
    while (i < lines.length && !isBlank(lines[i]) && (QUOTE.test(lines[i]) || !starts(lines, i))) inner.push(lines[i++].replace(QUOTE, ""));
    return { block: { kind: "quote", blocks: blocksIn(inner, depth + 1).map((f) => f.block) }, next: i };
  }
  const item = ITEM.exec(line);
  if (item) {
    const start = /\d/.test(item[2]) ? parseInt(item[2], 10) : null;
    return listFrom(lines, i, depth, { block: { kind: "list", start, items: [] }, base: item[1].length, mark: item[2].slice(-1) });
  }
  if (isTable(lines, i)) {
    const aligns = cells(lines[i + 1]).map((c): Align => (c.endsWith(":") ? (c.startsWith(":") ? "center" : "right") : "left"));
    return tableFrom(lines, i + 2, { kind: "table", aligns, head: cells(lines[i]).map((cell) => readInline(cell)), rows: [] });
  }
  return paragraphAt(lines, i, depth);
}

// A fence that never closes runs to the end, which is how one looks while it is written.
function codeAt(lines: string[], i: number, fence: string, language: string): Read {
  const indent = lines[i].search(/\S/);
  const inner: string[] = [];
  const isEnd = (line: string) => {
    const t = line.trim();
    return t.length >= fence.length && t === fence[0].repeat(t.length);
  };
  for (i++; i < lines.length && !isEnd(lines[i]); i++) inner.push(lines[i].slice(Math.min(indent, Math.max(lines[i].search(/\S/), 0))));
  return { block: { kind: "code", language, text: inner.join("\n") }, next: i + 1 };
}

function listFrom(lines: string[], i: number, depth: number, { block, base, mark }: Extract<Open, { mark: string }>): Read {
  const items = [...block.items], pieces: number[] = [], held = items.length;
  while (i < lines.length) {
    const item = ITEM.exec(lines[i]);
    if (!item || RULE.test(lines[i]) || item[2].slice(-1) !== mark || item[1].length > base + 1) break;
    pieces.push(i);
    const inner = [lines[i].slice(item[0].length)];
    // Two spaces count as inside an item whatever its mark, because models indent by two under "1." too.
    const inside = item[1].length + 2, full = item[0].length;
    for (i++; i < lines.length; i++) {
      const indent = lines[i].search(/\S/);
      if (indent < 0) {
        const next = afterBlanks(lines, i);
        if (next >= lines.length || lines[next].search(/\S/) < inside) break;
        for (; i < next; i++) inner.push("");
        i--;
      } else if (indent >= inside) inner.push(lines[i].slice(Math.min(indent, full)));
      else if (!starts(lines, i) && !isBlank(lines[i - 1])) inner.push(lines[i].trimStart());
      else break;
    }
    items.push(blocksIn(inner, depth + 1).map((f) => f.block));
    const next = afterBlanks(lines, i);
    if (next < lines.length && ITEM.test(lines[next])) i = next;
  }
  return {
    block: { ...block, items }, next: i, pieces,
    openAt: (piece) => ({ block: { ...block, items: items.slice(0, held + piece) }, base, mark }),
  };
}

function afterBlanks(lines: string[], i: number): number {
  while (i < lines.length && isBlank(lines[i])) i++;
  return i;
}

function cells(line: string): string[] {
  const row = line.trim().replace(/^\|/, "").replace(/(^|[^\\])\|$/, "$1");
  return row.split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, "|"));
}

// A short row stays short: filling it up would let a wide head multiply with many rows.
function tableFrom(lines: string[], i: number, block: Table): Read {
  const rows = [...block.rows], pieces: number[] = [], held = rows.length;
  for (; i < lines.length && !isBlank(lines[i]) && lines[i].includes("|"); i++) {
    pieces.push(i);
    rows.push(cells(lines[i]).slice(0, block.head.length).map((cell) => readInline(cell)));
  }
  return { block: { ...block, rows }, next: i, pieces, openAt: (piece) => ({ block: { ...block, rows: rows.slice(0, held + piece) } }) };
}

function paragraphAt(lines: string[], i: number, depth: number): Read {
  const inner = [lines[i++].trim()];
  while (i < lines.length && !isBlank(lines[i]) && (depth >= DEEPEST || !starts(lines, i))) inner.push(lines[i++].trim());
  return { block: { kind: "paragraph", parts: readInline(inner.join("\n")) }, next: i };
}

const MARKS = [["**", "strong"], ["__", "strong"], ["~~", "strike"], ["*", "em"], ["_", "em"]] as const;
const ADDRESS = /(?:https?:\/\/|mailto:)[^\s<>]+/y;
const isWord = (c: string | undefined) => !!c && /[\p{L}\p{N}]/u.test(c);

// A mark that never closes stays as it was typed.
function readInline(s: string, depth = 0): Inline[] {
  const parts: Inline[] = [];
  // Marks with no end ahead. It holds for the rest of the text too, so each is looked for in vain once.
  const endless = new Set<string>();
  let plain = "", i = 0;
  let brackets: Map<number, number> | undefined, parens: Map<number, number> | undefined;
  const add = (part: Inline) => {
    if (plain) parts.push({ kind: "text", text: plain });
    plain = "";
    parts.push(part);
  };
  while (i < s.length) {
    const c = s[i];
    if (c === "\\" && /[!-/:-@[-`{-~]/.test(s[i + 1] ?? "")) { plain += s[i + 1]; i += 2; continue; }
    if (c === "\n") { add({ kind: "break" }); i++; continue; }
    if (c === "`") {
      let run = i;
      while (s[run] === "`") run++;
      const ticks = s.slice(i, run);
      const end = closing(s, i + ticks.length, ticks);
      if (end < 0) { plain += ticks; i += ticks.length; continue; }
      const code = s.slice(i + ticks.length, end).replace(/\n/g, " ");
      add({ kind: "code", text: code.startsWith(" ") && code.endsWith(" ") && code.trim() ? code.slice(1, -1) : code });
      i = end + ticks.length;
      continue;
    }
    if (depth < DEEPEST) {
      const label = c === "[" ? i : c === "!" && s[i + 1] === "[" ? i + 1 : -1;
      const link = label < 0 ? null : linkAt(s, label, brackets ??= pairsIn(s, "[", "]"), parens ??= pairsIn(s, "(", ")"));
      if (link) {
        add({ kind: "link", address: link.address, parts: readInline(link.label || link.address, depth + 1) });
        i = link.next;
        continue;
      }
      const mark = MARKS.find(([m]) => s.startsWith(m, i));
      const end = mark ? markEnd(s, i, mark[0], endless) : -1;
      if (mark && end > 0) {
        add({ kind: mark[1], parts: readInline(s.slice(i + mark[0].length, end), depth + 1) });
        i = end + mark[0].length;
        continue;
      }
      if (mark) { plain += mark[0]; i += mark[0].length; continue; }
    }
    if (c === "<") {
      const address = addressAt(s, i + 1);
      if (address && s[i + 1 + address.length] === ">") {
        add({ kind: "link", address, parts: [{ kind: "text", text: address }] });
        i += address.length + 2;
        continue;
      }
    }
    if ((c === "h" || c === "m") && !isWord(s[i - 1])) {
      const address = withoutStops(addressAt(s, i));
      if (address) {
        add({ kind: "link", address, parts: [{ kind: "text", text: address }] });
        i += address.length;
        continue;
      }
    }
    plain += c;
    i++;
  }
  if (plain) parts.push({ kind: "text", text: plain });
  return parts;
}

// The next run of exactly these ticks, -1 when there is none.
function closing(s: string, from: number, ticks: string): number {
  for (let at = s.indexOf(ticks, from); at >= 0; at = s.indexOf(ticks, at)) {
    let end = at + ticks.length;
    if (s[end] !== "`") return at;
    while (s[end] === "`") end++;
    at = end;
  }
  return -1;
}

function markEnd(s: string, at: number, mark: string, endless: Set<string>): number {
  const open = at + mark.length;
  if (endless.has(mark) || !s[open] || /\s/.test(s[open]) || (mark[0] === "_" && isWord(s[at - 1]))) return -1;
  for (let end = s.indexOf(mark, open + 1); end >= 0; end = s.indexOf(mark, end + 1)) {
    if (/\s/.test(s[end - 1]) || s[end - 1] === "\\") continue;
    if (mark.length === 1 && (s[end + 1] === mark || s[end - 1] === mark)) {
      // A doubled mark inside belongs to bold, unless it is the third of three that close both.
      if (s[end + 1] === mark) { end++; if (s[end + 1] === mark) return end + 1; }
      continue;
    }
    if (mark.length === 2 && s[end + 2] === mark[0]) end++;
    if (mark[0] === "_" && isWord(s[end + mark.length])) continue;
    return end;
  }
  endless.add(mark);
  return -1;
}

function addressAt(s: string, at: number): string {
  ADDRESS.lastIndex = at;
  return ADDRESS.exec(s)?.[0] ?? "";
}

// An address as it stands in a sentence, without the stops and marks that follow it.
function withoutStops(address: string): string {
  let end = address.length;
  while (end && ".,;:!?'\"*_~])".includes(address[end - 1])) end--;
  const rest = address.slice(0, end);
  return address[end] === ")" && rest.includes("(") ? `${rest})` : rest;
}

// Where each `open` is closed. An address holds no line break, so a paren is closed on its own line or not at all.
function pairsIn(s: string, open: string, close: string): Map<number, number> {
  const pairs = new Map<number, number>();
  let waiting: number[] = [];
  for (let i = 0; i < s.length; i++) {
    if (s[i] === "\\" && open === "[") i++;
    else if (s[i] === "\n" && open === "(") waiting = [];
    else if (s[i] === open) waiting.push(i);
    else if (s[i] === close && waiting.length) pairs.set(waiting.pop()!, i);
  }
  return pairs;
}

function linkAt(s: string, at: number, brackets: Map<number, number>, parens: Map<number, number>): { label: string; address: string; next: number } | null {
  const end = brackets.get(at) ?? -1;
  const close = end >= 0 ? parens.get(end + 1) ?? -1 : -1;
  if (close < 0) return null;
  let address = s.slice(end + 2, close).trim();
  const title = /["']$/.test(address) ? address.search(/\s["']/) : -1;
  if (title >= 0) address = address.slice(0, title).trimEnd();
  address = address.replace(/^<(.*)>$/, "$1");
  return address ? { label: s.slice(at + 1, end), address, next: close + 1 } : null;
}
