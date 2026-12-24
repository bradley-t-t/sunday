import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";
import { cn } from "@/utils/classes/ClassNameUtility";
import { fade, spring } from "@/constants/motions/MotionConstants";

interface SidePanelProps {
  label: string;
  side: "left" | "right";
  width: number;
  isOpen: boolean;
  isOver: boolean;            // lies over the chat instead of beside it
  children: ReactNode;
}

const GAP = 8;

// A panel that slides in from its edge of the window, and makes its own room when there is some. It moves
// by its inset, not a transform: the parts that drag the window are only found again by a layout.
export function SidePanel({ label, side, width, isOpen, isOver, children }: SidePanelProps) {
  const isStill = useReducedMotion();
  const at = (inset: number, opacity: number) => ({ [side]: inset, opacity });
  const away = at(isStill ? GAP : -width, 0);
  return (
    <>
      <motion.div aria-hidden initial={false} animate={{ width: isOpen && !isOver ? width + GAP : 0 }} transition={isStill ? { duration: 0 } : spring} className="shrink-0" />
      <AnimatePresence initial={false}>
        {isOpen && (
          <motion.aside key="panel" aria-label={label} style={{ width }}
            initial={away} animate={at(GAP, 1)} exit={away} transition={{ ...spring, opacity: fade }}
            className={cn("no-drag absolute inset-y-2 z-30 flex flex-col overflow-hidden rounded-card border border-edge bg-panel", isOver && "shadow-lift backdrop-blur-2xl")}>
            {children}
          </motion.aside>
        )}
      </AnimatePresence>
    </>
  );
}
