import { X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { Button } from "@/components/controls/Button";
import type { DictationPhase, DictationTrouble } from "@/hooks/dictations/useDictation";
import { cn } from "@/utils/classes/ClassNameUtility";
import { fade, spring } from "@/constants/motions/MotionConstants";

const REFUSED = window.chat.platform === "darwin"
  ? "Sunday isn't allowed to use the microphone. Turn it on in System Settings, under Privacy & Security, Microphone."
  : "Sunday isn't allowed to use the microphone. Turn it on in Settings, under Privacy & security, Microphone, with desktop apps allowed.";
const TROUBLES: Record<DictationTrouble, string> = {
  refused: REFUSED,
  missing: "No microphone is answering. Check that one is connected, then press the microphone again.",
  unrecorded: "Nothing was recorded, because the microphone was still starting. Press it again and speak once Listening appears.",
  unheard: "No words were heard. Check that the microphone isn't muted, then press it again.",
  unreachable: "Sunday is out of reach, so the last words weren't written down. Everything before them is kept.",
};

interface DictationNoteProps {
  phase: DictationPhase;
  trouble: DictationTrouble | null;
  isBehind: boolean;
  onDismiss: () => void;
}

// What dictation is doing, or why it stopped, in a row that opens over the message field. The
// conversation reads data-note to keep clear of it.
export function DictationNote({ phase, trouble, isBehind, onDismiss }: DictationNoteProps) {
  const state = phase === "listening" || phase === "finishing" ? (isBehind ? "Catching Up" : "Listening") : "";
  const isShown = !!state || (!!trouble && phase === "off");
  return (
    <AnimatePresence initial={false}>
      {isShown && (
        <motion.div data-note={state ? "state" : "trouble"} initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
          transition={{ height: spring, opacity: fade }} className="overflow-hidden">
          <div role={state ? "status" : "alert"} className="flex min-h-10 items-center gap-2.5 border-b border-edge py-1 pr-2 pl-5 text-row">
            {state
              ? (
                <>
                  <span className={cn("size-1.5 animate-[breathe_1.6s_ease-in-out_infinite] rounded-full", isBehind ? "bg-sunday" : "bg-owner")} />
                  <span>{state}</span>
                  {phase === "listening" && <span className="ml-auto pr-2 text-label text-soft">Esc to End</span>}
                </>
              ) : (
                <>
                  <span className={cn("size-1.5 shrink-0 rounded-full", trouble === "unreachable" ? "bg-trouble" : "bg-needs")} />
                  <p className="flex-1 py-1 text-pretty">{TROUBLES[trouble!]}</p>
                  <Button size="icon" aria-label="Dismiss" onClick={onDismiss}><X className="size-4" /></Button>
                </>
              )}
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
