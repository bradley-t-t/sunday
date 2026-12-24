import { Search, SquarePen, Trash2, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { memo, useMemo, useState } from "react";
import { Button } from "@/components/controls/Button";
import { ScrollArea } from "./ScrollArea";
import type { ChatSummary } from "@/models/chats/Chat";
import { dayOf } from "@/utils/chats/ChatDayUtility";
import { cn } from "@/utils/classes/ClassNameUtility";
import { rise } from "@/constants/motions/MotionConstants";

interface ChatListProps {
  chats: ChatSummary[];
  openId: string;
  isPrivate: boolean;
  isLocked: boolean;          // the private chats are, and none can be listed
  isMac: boolean;
  onNew: () => void;
  onOpen: (id: string) => void;
  onRemove: (id: string) => void;
}

type Entry = { key: string; day: string } | { key: string; chat: ChatSummary };

export const ChatList = memo(function ChatList({ chats, openId, isPrivate, isLocked, isMac, onNew, onOpen, onRemove }: ChatListProps) {
  const [words, setWords] = useState("");
  const entries = useMemo(() => {
    const sought = words.trim().toLowerCase(), found: Entry[] = [];
    let day = "";
    for (const chat of chats) {
      if (chat.private !== isPrivate || !chat.title.toLowerCase().includes(sought)) continue;
      if (dayOf(chat.updated) !== day) found.push({ key: day = dayOf(chat.updated), day });
      found.push({ key: chat.id, chat });
    }
    return found;
  }, [chats, isPrivate, words]);
  // Rows are measured for a move only when their order changes, never because the list was scrolled.
  const order = entries.map((e) => e.key).join();

  return (
    <>
      <div className={cn("drag shrink-0", isMac ? "h-11" : "h-2.5")} />
      <div className="flex shrink-0 flex-col gap-1.5 px-2.5">
        <button type="button" onClick={onNew} className="no-drag group flex h-9 items-center gap-2.5 rounded-row px-2.5 text-row font-medium transition-colors hover:bg-well">
          <SquarePen className="size-4" strokeWidth={1.75} />
          New Chat
          <kbd className="ml-auto font-sans text-label font-normal text-soft">{isMac ? "⌘N" : "Ctrl N"}</kbd>
        </button>
        <label className="flex h-9 cursor-text items-center gap-2.5 rounded-row bg-well px-2.5 text-row text-soft outline-sunday focus-within:outline-2">
          <Search className="size-4 shrink-0" strokeWidth={1.75} />
          <input value={words} onChange={(e) => setWords(e.target.value)} placeholder="Search" aria-label="Search chats" className="min-w-0 flex-1 bg-transparent text-ink outline-none placeholder:text-soft" />
          {words && <button type="button" aria-label="Clear Search" onClick={() => setWords("")} className="-mr-1 grid size-6 place-items-center rounded-full hover:text-ink"><X className="size-3.5" /></button>}
        </label>
      </div>
      <ScrollArea className="mt-1 flex-1" viewportClassName="px-2.5 pb-3">
        {!entries.length && <p className="px-2.5 pt-4 text-row text-soft">{isLocked ? "Locked" : words ? "No matches" : isPrivate ? "No private chats yet" : "No chats yet"}</p>}
        <AnimatePresence initial={false} mode="popLayout">
          {entries.map((entry) => (
            <motion.div key={entry.key} layout="position" layoutDependency={order} variants={rise} initial="hidden" animate="shown" exit="gone">
              {"day" in entry
                ? <h2 className="px-2.5 pt-4 pb-1 text-label font-medium text-soft">{entry.day}</h2>
                : <ChatRow chat={entry.chat} isOpen={entry.chat.id === openId} onOpen={onOpen} onRemove={onRemove} />}
            </motion.div>
          ))}
        </AnimatePresence>
      </ScrollArea>
    </>
  );
});

interface ChatRowProps {
  chat: ChatSummary;
  isOpen: boolean;
  onOpen: (id: string) => void;
  onRemove: (id: string) => void;
}

function ChatRow({ chat, isOpen, onOpen, onRemove }: ChatRowProps) {
  // The first press asks, the second deletes. Leaving the row takes the question back.
  const [isSure, setIsSure] = useState(false);
  return (
    <div onMouseLeave={() => setIsSure(false)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setIsSure(false); }}
      className={cn("group relative flex h-9 items-center rounded-row transition-colors", isOpen ? "bg-well" : "hover:bg-well/60")}>
      <button type="button" title={chat.title} aria-current={isOpen || undefined} onClick={() => onOpen(chat.id)}
        className={cn("h-full min-w-0 flex-1 truncate rounded-row px-2.5 text-left text-row", isOpen && "font-medium")}>
        {chat.title}
      </button>
      {chat.writing && <span role="img" aria-label="Sunday is writing" title="Sunday is writing" className="mr-3 size-2 shrink-0 animate-[breathe_1.6s_ease-in-out_infinite] rounded-full bg-sunday group-focus-within:hidden group-hover:hidden" />}
      <Button variant={isSure ? "trouble" : "ghost"} onClick={() => (isSure ? onRemove(chat.id) : setIsSure(true))} aria-label={isSure ? `Delete ${chat.title} for good` : `Delete ${chat.title}`} title={isSure ? undefined : "Delete"}
        className={cn("absolute right-0.5 opacity-0 group-focus-within:static group-focus-within:mr-0.5 group-focus-within:opacity-100 group-hover:static group-hover:mr-0.5 group-hover:opacity-100", isSure ? "px-2.5 text-label" : "px-2")}>
        {isSure ? "Delete?" : <Trash2 className="size-4" strokeWidth={1.75} />}
      </Button>
    </div>
  );
}
