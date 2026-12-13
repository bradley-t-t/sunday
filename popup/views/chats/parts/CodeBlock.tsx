import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/controls/Button";
import { cn } from "@/utils/classes/ClassNameUtility";

const COPIED_MS = 1600;

// Always drawn when the code is wider than the block. The system's own bar hides until it is used.
const BAR = "[&::-webkit-scrollbar]:h-2 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:border-2 [&::-webkit-scrollbar-thumb]:border-transparent [&::-webkit-scrollbar-thumb]:bg-ink/30 [&::-webkit-scrollbar-thumb]:bg-clip-padding [&::-webkit-scrollbar-track]:mx-3";

export function CodeBlock({ language, text }: { language: string; text: string }) {
  const [copied, setCopied] = useState(0);
  useEffect(() => {
    if (!copied) return;
    const back = setTimeout(setCopied, COPIED_MS, 0);
    return () => clearTimeout(back);
  }, [copied]);
  const copy = () => navigator.clipboard.writeText(text).then(() => setCopied((n) => n + 1), () => setCopied(0));
  return (
    <figure className="my-1 overflow-hidden rounded-card border border-edge bg-panel">
      <figcaption className="flex h-10 items-center justify-between border-b border-edge pr-1 pl-4 text-label text-soft select-none">
        <span className="font-mono">{language || "text"}</span>
        <Button className="text-label" onClick={copy}>
          {copied ? <Check className="size-3.5 text-finished" /> : <Copy className="size-3.5" />}
          <span aria-live="polite">{copied ? "Copied" : "Copy"}</span>
        </Button>
      </figcaption>
      <pre className={cn("mb-1 overflow-x-auto px-4 pt-3 pb-2 font-mono text-[13px] leading-[1.65] wrap-normal", BAR)}><code>{text}</code></pre>
    </figure>
  );
}
