// Sunday's chat window: the chats on the left, the open one in the middle, and on the right how Sunday
// is, the files it wrote and the steps it took. The chats are the same on every device, and a reply goes
// on while another chat is open. Private Mode has chats of its own, listed only while it is on.

import { MotionConfig, motion, useReducedMotion } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { TooltipProvider } from "./parts/Tooltip";
import { LightRing } from "./parts/LightRing";
import { useChat, wakeRemembered } from "@/hooks/chats/useChat";
import { usePanels } from "@/hooks/chats/usePanels";
import type { Activity } from "@/models/chats/Chat";
import "@/styles/ChatTheme.css";
import { greetingAt } from "@/utils/chats/ChatDayUtility";
import { cn } from "@/utils/classes/ClassNameUtility";
import { fade, spring, travel } from "@/constants/motions/MotionConstants";
import { ChatDetails } from "./parts/ChatDetails";
import { ChatHeader } from "./parts/ChatHeader";
import { ChatList } from "./parts/ChatList";
import { Composer } from "./parts/Composer";
import { Conversation } from "./parts/Conversation";
import { PrivateLock } from "./parts/PrivateLock";
import { SidePanel } from "./parts/SidePanel";

const isMac = window.chat.platform === "darwin";

function ChatView() {
  const chat = useChat();
  const { side, detail, toggle, stepAside } = usePanels();
  const isStill = useReducedMotion();
  const [isDictating, setIsDictating] = useState(false);
  const micLevel = useRef<() => number>(() => 0);
  const field = useRef<HTMLDivElement>(null);

  const { startOver, stop, writing, isPrivate, lines, open } = chat;
  const isLocked = isPrivate && chat.lock !== "open";
  const isWriting = !!writing, isGreeting = !lines.length;
  const isCovered = side.isOpen && side.isOver || detail.isOpen && detail.isOver;
  const key = writing?.key ?? "";
  const isWaking = chat.status === "waking" && !!chat.model?.local;
  const activity: Activity = isDictating ? "dictating" : !isWriting || isWaking && !lines.at(-1)?.text ? "resting" : lines.at(-1)?.text ? "writing" : "thinking";

  const readLevel = useCallback(() => micLevel.current(), []);
  const onActivity = useCallback((now: "resting" | "dictating", level: () => number) => {
    micLevel.current = level;
    setIsDictating(now === "dictating");
  }, []);
  const onNew = useCallback(() => { startOver(); stepAside(); }, [startOver]);
  const onOpen = useCallback((id: string) => { open(id); stepAside(); }, [open]);

  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      const pressed = e.key.toLowerCase(), mod = e.metaKey || e.ctrlKey;
      // An open menu and dictation close on Escape themselves. A tooltip does too, but isn't worth a press.
      if (e.key === "Escape" && !isDictating && !document.querySelector("[role=menu][data-state=open]")) {
        if (isCovered) stepAside();
        else if (isWriting) stop();
      }
      if (mod && pressed === "n") { e.preventDefault(); onNew(); }
      if (mod && pressed === "w" && !isMac) { e.preventDefault(); window.chat.close(); }
    };
    // Ahead of the menu, which would be closed by the time this looked.
    window.addEventListener("keydown", press, true);
    return () => window.removeEventListener("keydown", press, true);
  }, [isWriting, isDictating, isCovered, stop, onNew]);

  // The small ring hangs from the field's last line, which is below the box it is placed in.
  useEffect(() => {
    const el = field.current!;
    const sized = new ResizeObserver(() => el.closest("main")!.style.setProperty("--field", `${el.offsetHeight}px`));
    sized.observe(el);
    return () => sized.disconnect();
  }, []);

  return (
    <div className="relative flex h-full">
      <SidePanel label="Chats" side="left" width={264} isOpen={side.isOpen} isOver={side.isOver}>
        <ChatList chats={chat.chats} openId={chat.openId} isPrivate={isPrivate} isLocked={isLocked} isMac={isMac} onNew={onNew} onOpen={onOpen} onRemove={chat.remove} />
      </SidePanel>

      <motion.main initial={false} animate={{ "--open": isGreeting ? 1 : 0 }} transition={isStill ? { duration: 0 } : spring} className="group/main relative flex min-w-0 flex-1 flex-col">
        <ChatHeader title={chat.title} isPrivate={isPrivate} isSideOpen={side.isOpen} isDetailOpen={detail.isOpen} isCovered={side.isOpen && side.isOver} hasLights={isMac && (!side.isOpen || side.isOver)}
          models={chat.models} model={chat.model} onSide={() => toggle("side")} onDetail={() => toggle("detail")} onPrivate={() => startOver(!isPrivate)} onPick={chat.pick} />

        <div aria-hidden className="room-above shrink-0" />
        <div className="@container-size relative min-h-0 flex-1">
          <div className="stage absolute inset-0">
            {/* One ring, so its light travels from the greeting to the composer. The small one sits
                level with the last line of the field, just below this box. */}
            <motion.div layout layoutDependency={isGreeting} transition={travel}
              className={cn("pointer-events-none absolute", isGreeting ? "top-[calc(50%-var(--ring)/2)] left-[calc(50%-var(--ring)/2)] size-(--ring)" : "top-[calc(100%+var(--field,54px)-51px)] left-[max(16px,calc(50%-374px))] size-12")}>
              <LightRing activity={activity} level={readLevel} size={isGreeting ? "large" : "small"} className="size-full" />
            </motion.div>
            <div className="absolute inset-0">
              <Conversation lines={lines} writing={key} isWaking={isWaking} greeting={isPrivate ? "Private Mode" : greetingAt(new Date().getHours())} lock={isPrivate ? chat.lock : undefined} onRetry={chat.retry} onReveal={chat.reveal} />
            </div>
          </div>
        </div>

        <div className="room-composer relative z-10 mx-auto w-full max-w-195 shrink-0 px-6">
          <div className="pl-[calc((1-var(--open))*52px)]">
            <div ref={field}>{isLocked ? <PrivateLock lock={chat.lock} /> : <Composer isWriting={isWriting} isPrivate={isPrivate} draft={chat.draft} onSend={chat.send} onStop={stop} onActivity={onActivity} />}</div>
            <motion.p initial={false} animate={{ opacity: isWriting ? 1 : 0 }} transition={fade} aria-hidden={!isWriting} className="h-8 pt-1.5 text-center text-label text-soft">Esc to Stop</motion.p>
          </div>
        </div>
      </motion.main>

      {isCovered && <div aria-hidden onClick={stepAside} className="absolute inset-0 z-25" />}
      <SidePanel label="Details" side="right" width={280} isOpen={detail.isOpen} isOver={detail.isOver}>
        <ChatDetails lines={lines} writing={key} status={chat.status} model={chat.model} isPrivate={isPrivate} isMac={isMac} onReveal={chat.reveal} />
      </SidePanel>
    </div>
  );
}

wakeRemembered();
createRoot(document.getElementById("root")!).render(
  <MotionConfig reducedMotion="user" transition={spring}>
    <TooltipProvider delayDuration={400}>
      <ChatView />
    </TooltipProvider>
  </MotionConfig>,
);
