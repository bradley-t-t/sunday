import { Fragment, memo, useMemo, useRef } from "react";
import { cn } from "@/utils/classes/ClassNameUtility";
import { readMarkdown, type Align, type Block, type Inline, type Reading } from "@/utils/markdowns/MarkdownUtility";
import { CodeBlock } from "./CodeBlock";

const HEADINGS = ["text-[20px] leading-snug tracking-[-0.015em]", "text-[17px] leading-snug tracking-[-0.01em]", "text-body"];
const ALIGNS = { left: "text-left", center: "text-center", right: "text-right" };

// Draws a model's markdown as elements, never as HTML. While `text` grows, only its last part is read
// and drawn again.
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  const last = useRef<Reading>(undefined);
  const { blocks } = useMemo(() => (last.current = readMarkdown(text, last.current)), [text]);
  return <div className="flex flex-col gap-3 wrap-anywhere select-text">{blocks.map((block, i) => <BlockPart key={i} block={block} />)}</div>;
});

const BlockPart = memo(function BlockPart({ block }: { block: Block }) {
  switch (block.kind) {
    case "paragraph": return <p><Words parts={block.parts} /></p>;
    case "heading": {
      const Tag = `h${Math.min(block.level + 1, 6)}` as "h2";
      return <Tag className={cn("mt-3 font-medium first:mt-0", HEADINGS[block.level - 1] ?? HEADINGS[2])}><Words parts={block.parts} /></Tag>;
    }
    case "code": return <CodeBlock language={block.language} text={block.text} />;
    case "quote": return <blockquote className="flex flex-col gap-3 border-l-2 border-ink/20 pl-4 text-soft"><Blocks blocks={block.blocks} /></blockquote>;
    case "list": {
      const Tag = block.start === null ? "ul" : "ol";
      return (
        <Tag start={block.start ?? undefined} className={cn("flex flex-col gap-1.5 pl-6 marker:text-soft", block.start === null ? "list-disc" : "list-decimal marker:tabular-nums")}>
          {block.items.map((item, i) => <Item key={i} blocks={item} />)}
        </Tag>
      );
    }
    case "table": return (
      <div className="my-1 overflow-x-auto rounded-row border border-edge">
        <table className="w-full border-collapse text-row">
          <thead className="bg-well">
            <tr>{block.head.map((cell, i) => <th key={i} className={cn("px-3 py-2 font-medium", ALIGNS[block.aligns[i]])}><Words parts={cell} /></th>)}</tr>
          </thead>
          <tbody>
            {block.rows.map((row, i) => <Row key={i} cells={row} aligns={block.aligns} />)}
          </tbody>
        </table>
      </div>
    );
    case "rule": return <hr className="my-2 border-edge" />;
  }
});

const Item = memo(function Item({ blocks }: { blocks: Block[] }) {
  return <li className="pl-1"><div className="flex flex-col gap-1.5"><Blocks blocks={blocks} /></div></li>;
});

const Row = memo(function Row({ cells, aligns }: { cells: Inline[][]; aligns: Align[] }) {
  return (
    <tr className="border-t border-edge">
      {cells.map((cell, i) => <td key={i} className={cn("min-w-20 px-3 py-2 align-top tabular-nums", ALIGNS[aligns[i]])}><Words parts={cell} /></td>)}
    </tr>
  );
});

function Blocks({ blocks }: { blocks: Block[] }) {
  return blocks.map((block, i) => <BlockPart key={i} block={block} />);
}

function Words({ parts }: { parts: Inline[] }) {
  return parts.map((part, i) => <Fragment key={i}><Word part={part} /></Fragment>);
}

function Word({ part }: { part: Inline }) {
  switch (part.kind) {
    case "text": return part.text;
    case "break": return <br />;
    case "code": return <code className="rounded-[5px] bg-well px-[0.35em] py-[0.12em] font-mono text-[0.88em]">{part.text}</code>;
    case "strong": return <strong className="font-semibold"><Words parts={part.parts} /></strong>;
    case "em": return <em><Words parts={part.parts} /></em>;
    case "strike": return <s><Words parts={part.parts} /></s>;
    case "link": return <Address part={part} />;
  }
}

// Shows where a link goes instead of going there: the window opens no pages.
function Address({ part }: { part: Extract<Inline, { kind: "link" }> }) {
  const [only] = part.parts;
  const isBare = part.parts.length === 1 && only.kind === "text" && only.text === part.address;
  if (isBare) return <span className="text-sunday">{part.address}</span>;
  return <><Words parts={part.parts} /> <span className="text-[0.88em] text-sunday">({part.address.replace(/^https?:\/\//, "")})</span></>;
}
