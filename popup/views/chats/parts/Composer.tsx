import { ArrowUp, LoaderCircle, Mic, Square } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Button } from "@/components/controls/Button";
import { Tooltip } from "@/components/controls/Tooltip";
import { useDictation } from "@/hooks/dictations/useDictation";
import type { Draft } from "@/models/chats/Chat";
import { spaced } from "@/utils/audio/TranscriptUtility";
import { cn } from "@/utils/classes/ClassNameUtility";
import { morph } from "@/utils/motions/MotionUtility";
import { DictationNote } from "./DictationNote";

interface ComposerProps {
  isWriting: boolean;
  isPrivate: boolean;
  draft: Draft;
  onSend: (text: string) => void;
  onStop: () => void;
  onActivity: (activity: "resting" | "dictating", level: () => number) => void;
}

// Takes the caret when draft.key changes and when a reply ends. An Escape it uses itself is marked
// with preventDefault, so it doesn't also stop the reply.
export function Composer({ isWriting, isPrivate, draft, onSend, onStop, onActivity }: ComposerProps) {
  const [text, setText] = useState(draft.text);
  const [isSending, setIsSending] = useState(false);   // waiting for the last words before it sends
  const field = useRef<HTMLTextAreaElement>(null);
  const open = useRef({ draft, text });
  const spokenInto = useRef(open.current);
  const sendWhenHeard = useRef(false);
  const composing = useRef<{ done: Promise<void>; end: () => void }>(null);   // an input method's unfinished word

  const isHome = () => spokenInto.current.draft.slot() === open.current.draft.slot();

  // The chat the words were spoken into gets them, even when another one is open by now.
  const { phase, trouble, isBehind, level, start, stop, dismiss } = useDictation(async (words) => {
    if (isHome()) await composing.current?.done;
    const home = spokenInto.current, el = field.current;
    if (!isHome() || !el) {
      home.text += spaced(home.text, words, "");
      home.draft.keep(home.text);
      return;
    }
    const at = el.selectionEnd, before = el.value.slice(0, at), after = el.value.slice(at);
    const added = spaced(before, words, after);
    flushSync(() => change(before + added + after));
    const caret = at + added.length - (after && added.endsWith(" ") ? 1 : 0);
    el.setSelectionRange(caret, caret);
    el.scrollTop = el.scrollHeight * (caret / el.value.length);
  });
  const isDictating = phase !== "off";

  const change = (next: string) => {
    open.current.text = next;
    setText(next);
    open.current.draft.keep(next);
  };
  const endComposing = () => { composing.current?.end(); composing.current = null; };
  const cancelSend = () => { sendWhenHeard.current = false; setIsSending(false); };

  useLayoutEffect(() => {
    if (open.current.draft.key === draft.key) { open.current.draft = draft; return; }
    open.current = { draft, text: draft.text };
    setText(draft.text);
    endComposing();   // no event says so when the text is replaced under it
    cancelSend();
    dismiss();
    void stop();
  });
  useEffect(() => { if (!isWriting) field.current?.focus(); }, [draft.key, isWriting]);
  useEffect(() => { onActivity(isDictating ? "dictating" : "resting", level); }, [isDictating]);

  const dictate = () => {
    if (isDictating) { void stop(); return; }
    spokenInto.current = open.current;
    field.current?.focus();
    start();
  };

  const send = async () => {
    if (isWriting || sendWhenHeard.current || (!text.trim() && !isDictating)) return;
    if (isDictating && isHome()) {
      sendWhenHeard.current = true;
      setIsSending(true);
      const isWhole = await stop();
      const isWanted = sendWhenHeard.current;
      cancelSend();
      if (!isWhole || !isWanted) return;
    }
    const message = open.current.text.trim();
    if (!message) return;
    dismiss();
    change("");
    onSend(message);
  };

  const endByEscape = useCallback((e: KeyboardEvent) => {
    if (e.key !== "Escape" || e.isComposing) return;
    e.preventDefault();
    cancelSend();
    void stop();
  }, [stop]);
  useEffect(() => {
    if (!isDictating) return;
    // Ahead of the window's own Escape.
    window.addEventListener("keydown", endByEscape, true);
    return () => window.removeEventListener("keydown", endByEscape, true);
  }, [isDictating, endByEscape]);

  const canSend = isWriting || (!isSending && (!!text.trim() || phase === "listening"));
  const face = isWriting ? "Stop" : "Send";
  return (
    <div className="group/composer relative">
      {/* The card lies behind the field and rises over what is above for the note, so the field, its
          buttons and the rest of the page stay where they are. */}
      <div className="@container-size absolute inset-0">
        <div className={cn("absolute inset-x-0 bottom-0 rounded-composer border border-edge bg-raised shadow-lift transition-[border-color] duration-200 group-focus-within/composer:border-ink/25", phase === "listening" && "border-owner/50 group-focus-within/composer:border-owner/50")}>
          <DictationNote phase={phase} trouble={trouble} isBehind={isBehind} onDismiss={dismiss} />
          <div className="h-[calc(100cqh-2px)]" />
        </div>
      </div>
      <div className="relative flex items-end gap-1.5 p-[9px]">
        <textarea ref={field} rows={1} value={text} aria-label="Message" placeholder={isPrivate ? "Private Message" : "Message Sunday"}
          className="field-sizing-content max-h-60 min-h-9 min-w-0 flex-1 resize-none bg-transparent py-1.5 pl-3 outline-none placeholder:text-soft"
          onChange={(e) => change(e.target.value)}
          onCompositionStart={() => { let end = () => {}; composing.current ??= { done: new Promise((done) => { end = done; }), end: () => end() }; }}
          onCompositionEnd={endComposing}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }} />
        <Tooltip label={isDictating ? "End Dictation (Esc)" : "Dictate"} side="top">
          <Button size="round" aria-label="Dictate" aria-pressed={isDictating} disabled={phase === "finishing"} onClick={dictate}
            className={cn(phase === "listening" && "bg-owner/20 text-[color-mix(in_oklab,var(--owner),var(--ink)_30%)] hover:bg-owner/30 hover:text-[color-mix(in_oklab,var(--owner),var(--ink)_30%)]")}>
            {phase === "starting" || phase === "finishing"
              ? <LoaderCircle className="size-4.5 animate-spin" />
              : <Mic className="size-4.5" strokeWidth={1.9} />}
          </Button>
        </Tooltip>
        <Tooltip label={isWriting ? "Stop (Esc)" : "Send"} side="top">
          <Button variant="solid" size="round" aria-label={face} disabled={!canSend} onClick={isWriting ? onStop : () => void send()} className="relative disabled:opacity-25">
            <AnimatePresence initial={false}>
              <motion.span key={face} variants={morph} initial="hidden" animate="shown" exit="gone" className="absolute inset-0 grid place-items-center">
                {isWriting ? <Square className="size-3.5 fill-current" /> : <ArrowUp className="size-4.5" strokeWidth={2.25} />}
              </motion.span>
            </AnimatePresence>
          </Button>
        </Tooltip>
      </div>
    </div>
  );
}
