import { RotateCcw } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { memo } from "react";
import { Button } from "@/components/controls/Button";
import type { Line as ChatLine, Trouble } from "@/models/chats/Chat";
import { troubleText } from "@/utils/chats/TroubleUtility";
import { cn } from "@/utils/classes/ClassNameUtility";
import { rise } from "@/constants/motions/MotionConstants";
import { FileChips } from "./FileChips";
import { Markdown } from "./Markdown";
import { Steps } from "./Steps";

// These wait on something the owner does, so they carry the color for that.
const NEEDS_OWNER: Trouble[] = ["signedOut", "limit"];

interface LineProps {
  line: ChatLine;
  isWriting: boolean;
  isWaking: boolean;          // the model that writes it is still being started
  onRetry?: (line: ChatLine) => void;
  onReveal: (file: string) => void;
}

export const Line = memo(function Line({ line, isWriting, isWaking, onRetry, onReveal }: LineProps) {
  const isOwner = line.who === "you";
  return (
    <motion.article aria-label={isOwner ? "You" : "Sunday"} variants={rise} initial={line.isNew ? "hidden" : false} animate="shown" className={cn("flex flex-col", isOwner && "items-end")}>
      {isOwner
        ? <p className="max-w-[min(85%,34rem)] rounded-[20px] bg-well px-4 py-2 whitespace-pre-wrap wrap-anywhere select-text">{line.text}</p>
        : (
          <>
            <AnimatePresence initial={false}>
              {isWriting && (
                <motion.header key="state" exit={{ height: 0, opacity: 0 }} className="overflow-hidden text-label text-soft select-none">
                  <Pulse label={line.text ? "Writing" : isWaking ? "Waking Up" : "Thinking"} />
                </motion.header>
              )}
            </AnimatePresence>
            {line.steps.length > 0 && <Steps steps={line.steps} isWriting={isWriting} />}
            {line.text && <Markdown text={line.text} />}
            {line.files.length > 0 && <FileChips files={line.files} place={line.place} onReveal={onReveal} />}
          </>
        )}
      {line.trouble && (
        <div role="alert" className={cn("flex flex-wrap items-center gap-x-3 gap-y-1 text-row", (isOwner || line.text || line.steps.length > 0) && "mt-2")}>
          <span className="flex items-baseline gap-2.5">
            <span className={cn("size-1.5 shrink-0 -translate-y-px rounded-full", NEEDS_OWNER.includes(line.trouble) ? "bg-needs" : "bg-trouble")} />
            {troubleText(line.trouble, line.place)}
          </span>
          {onRetry && <Button variant="outline" onClick={() => onRetry(line)}><RotateCcw className="size-3.5" />Try Again</Button>}
        </div>
      )}
    </motion.article>
  );
});

const PULSE = { "Writing": "bg-sunday", "Thinking": "bg-thinking", "Waking Up": "bg-soft" };

function Pulse({ label }: { label: keyof typeof PULSE }) {
  return (
    <span className="flex items-center gap-2 pb-1">
      <span className={cn("size-1.5 animate-[breathe_1.6s_ease-in-out_infinite] rounded-full transition-colors duration-300", PULSE[label])} />
      {label}
    </span>
  );
}
