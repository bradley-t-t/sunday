import { Lock, PanelLeft, PanelRight } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { Button } from "@/components/controls/Button";
import { Tooltip } from "@/components/controls/Tooltip";
import type { ChatModel } from "@/models/chats/Chat";
import { cn } from "@/utils/classes/ClassNameUtility";
import { fade } from "@/utils/motions/MotionUtility";
import { ModelPicker } from "./ModelPicker";

interface ChatHeaderProps {
  title: string;
  isPrivate: boolean;
  isSideOpen: boolean;
  isDetailOpen: boolean;
  isCovered: boolean;         // the chats lie over it, and must get the presses there
  hasLights: boolean;         // the Mac's traffic lights lie over its left end
  models: ChatModel[];
  model?: ChatModel;
  onSide: () => void;
  onDetail: () => void;
  onPrivate: () => void;
  onPick: (id: string) => void;
}

export function ChatHeader({ title, isPrivate, isSideOpen, isDetailOpen, isCovered, hasLights, models, model, onSide, onDetail, onPrivate, onPick }: ChatHeaderProps) {
  return (
    <header className={cn("relative z-20 flex h-13 shrink-0 items-center gap-1 px-3 transition-[padding] duration-200", hasLights && "pl-22", isCovered ? "[&_button]:[-webkit-app-region:initial]" : "drag")}>
      <Tooltip label="Chats">
        <Button size="icon" aria-label="Chats" aria-expanded={isSideOpen} onClick={onSide}><PanelLeft className="size-4" strokeWidth={1.75} /></Button>
      </Tooltip>
      <h1 className="relative mx-1.5 h-5 min-w-0 flex-1 text-row leading-5 font-medium">
        <AnimatePresence initial={false}>
          <motion.span key={title} title={title} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={fade} className="absolute inset-0 truncate">{title}</motion.span>
        </AnimatePresence>
      </h1>
      {model && <ModelPicker models={models} model={model} isPrivate={isPrivate} onPick={onPick} />}
      <Tooltip label="Private Mode has chats of its own. Deleting one removes it for good.">
        <Button variant={isPrivate ? "solid" : "ghost"} aria-pressed={isPrivate} onClick={onPrivate} className="gap-1.5 rounded-full px-3"><Lock className="size-3.5" strokeWidth={2} />Private</Button>
      </Tooltip>
      <Tooltip label="Details">
        <Button size="icon" aria-label="Details" aria-expanded={isDetailOpen} onClick={onDetail}><PanelRight className="size-4" strokeWidth={1.75} /></Button>
      </Tooltip>
    </header>
  );
}
