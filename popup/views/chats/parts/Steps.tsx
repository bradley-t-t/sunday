import { ChevronRight } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/controls/Collapsible";
import { rise } from "@/utils/motions/MotionUtility";

// One row that names the step being taken, or how many there were, and opens to show them all.
export function Steps({ steps, isWriting }: { steps: string[]; isWriting: boolean }) {
  const label = isWriting ? steps.at(-1)! : `${steps.length} ${steps.length === 1 ? "Step" : "Steps"}`;
  return (
    <Collapsible className="mb-1.5">
      <CollapsibleTrigger className="group -ml-2 flex h-8 max-w-full items-center gap-1.5 rounded-row px-2 text-row text-soft transition-colors duration-150 hover:bg-well hover:text-ink">
        <ChevronRight className="size-3.5 shrink-0 transition-transform duration-200 group-data-[state=open]:rotate-90" />
        <AnimatePresence mode="popLayout" initial={false}>
          <motion.span key={isWriting ? steps.length : "all"} variants={rise} initial="hidden" animate="shown" exit="gone" className="truncate">{label}</motion.span>
        </AnimatePresence>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ol className="mt-1 mb-2 ml-1.5 flex flex-col gap-1.5 border-l border-edge pl-4 text-row text-soft select-text">
          {steps.map((step, i) => <li key={i} className="wrap-anywhere">{step}</li>)}
        </ol>
      </CollapsibleContent>
    </Collapsible>
  );
}
