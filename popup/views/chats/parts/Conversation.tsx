import { ArrowDown } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ScrollArea } from "./ScrollArea";
import { Tooltip } from "./Tooltip";
import { Button } from "@/components/controls/Button";
import type { Line as ChatLine, Lock } from "@/models/chats/Chat";
import { rise } from "@/constants/motions/MotionConstants";
import { Line } from "./Line";

const LOCK_WORDS: Record<Lock, string> = {
  unknown: "Sunday is out of reach.",
  new: "Choose a passphrase of 16 or more characters. Nothing else opens these chats, so if you forget it they are gone.",
  locked: "Only your passphrase opens these chats.",
  open: "Only your passphrase opens these chats.",
};
const FAR = 80;   // this far from the end, in pixels, the button back to it shows

interface ConversationProps {
  lines: ChatLine[];
  writing: string;            // the key of the line being written, "" when none is
  isWaking: boolean;          // the model is being started, and the line being written waits on that
  greeting: string;           // shown while there are no lines, inside the ring that ChatView draws
  lock?: Lock;                // the private chats', in Private Mode
  onRetry: (line: ChatLine) => void;
  onReveal: (file: string) => void;
}

// Fills the height it is given and scrolls itself. Its ground stays clear, since the ring is behind it.
export function Conversation({ lines, writing, isWaking, greeting, lock, onRetry, onReveal }: ConversationProps) {
  const { view, column, isAway, toEnd } = useEnd(lines.findLast((line) => line.who === "you")?.key);
  return (
    <div className="relative h-full">
      <ScrollArea className="h-full" viewportRef={view} viewportClassName="mask-t-from-[calc(100%-1.25rem)] mask-b-from-[calc(100%-2rem)]">
        <div ref={column} role="log" aria-label="Conversation" aria-busy={!!writing} className="mx-auto flex w-full max-w-3xl flex-col gap-7 px-6 pt-6 pb-12 group-has-data-[note=trouble]/main:pb-24 empty:p-0">
          {lines.map((line, i) => (
            <Line key={line.key} line={line} isWriting={line.key === writing} isWaking={isWaking && line.key === writing}
              onRetry={i === lines.length - 1 && !writing ? onRetry : undefined} onReveal={onReveal} />
          ))}
        </div>
      </ScrollArea>
      <AnimatePresence initial={false}>
        {!lines.length && (
          <motion.div key={greeting} variants={rise} initial="hidden" animate="shown" exit="gone"
            className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-2 px-6 text-center">
            <h1 className="text-greeting whitespace-nowrap">{greeting}</h1>
            {lock && <p className="max-w-[calc(var(--ring)*0.36)] text-row text-balance text-soft">{LOCK_WORDS[lock]}</p>}
          </motion.div>
        )}
        {isAway && lines.length > 0 && (
          <motion.div key="end" variants={rise} initial="hidden" animate="shown" exit="gone" className="pointer-events-none absolute inset-x-0 bottom-3 flex justify-center transition-[bottom] duration-200 group-has-data-note/main:bottom-14">
            <Tooltip label="Go to the End" side="top">
              <Button variant="outline" size="round" aria-label="Go to the End" onClick={toEnd}
                className="pointer-events-auto bg-raised text-soft shadow-lift backdrop-blur-xl hover:bg-raised hover:text-ink">
                <ArrowDown className="size-4" />
              </Button>
            </Tooltip>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

// Keeps the end in view while the content grows, until the reader moves up by any amount. It goes on
// once the reader is back at the end, and when the owner sends a message or opens another chat.
function useEnd(lastAsked: string | undefined) {
  const view = useRef<HTMLDivElement>(null);
  const column = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const seen = useRef({ top: 0, spare: 0 });   // where the page stood last, and how far it could scroll
  const [isAway, setIsAway] = useState(false);

  const look = () => {
    const el = view.current!;
    seen.current = { top: el.scrollTop, spare: el.scrollHeight - el.clientHeight };
    setIsAway(!following.current && seen.current.spare - seen.current.top > FAR);
  };
  const jump = () => {
    view.current!.scrollTop = view.current!.scrollHeight;
    look();
  };

  useEffect(() => {
    const el = view.current!;
    const onScroll = () => {
      const { top, spare } = seen.current, now = el.scrollHeight - el.clientHeight;
      // Content that got shorter moves the page up by itself.
      if (el.scrollTop < top && now >= spare) following.current = false;
      else if (now - el.scrollTop < 1) following.current = true;
      look();
    };
    const sized = new ResizeObserver(() => (following.current ? jump() : look()));
    el.addEventListener("scroll", onScroll, { passive: true });
    sized.observe(el);
    sized.observe(column.current!);
    return () => { el.removeEventListener("scroll", onScroll); sized.disconnect(); };
  }, []);

  useLayoutEffect(() => {
    following.current = true;
    jump();
  }, [lastAsked]);

  const toEnd = () => {
    following.current = true;
    setIsAway(false);
    const isStill = matchMedia("(prefers-reduced-motion: reduce)").matches;
    view.current!.scrollTo({ top: view.current!.scrollHeight, behavior: isStill ? "instant" : "smooth" });
  };
  return { view, column, isAway, toEnd };
}
