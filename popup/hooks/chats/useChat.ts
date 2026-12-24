import { useEffect, useMemo, useState } from "react";
import { LOCAL_MODEL, STATUSES } from "@/models/chats/Chat";
import type { ChatModel, ChatSummary, Draft, Line, Lock, SavedChat, SavedLine, Status, Trouble } from "@/models/chats/Chat";

interface ChatState {
  chats: ChatSummary[];       // private ones too, newest first
  models: ChatModel[];
  status: Status;
  openId: string;             // "" for a new chat
  isPrivate: boolean;
  lock: Lock;                 // the private chats'
  lines: Line[];
  count: number;              // how many lines the saved chat has
  writing: { id: string; key: string } | null;
  model: string;              // the model picked for the next message
  thread: number;             // goes up when another chat is opened or a new one is started
}

const remembered = () => localStorage.getItem("model") ?? "";

// Call it before the page has loaded: the app gets the local model ready for a window that has named
// no model by then.
export const wakeRemembered = () => window.chat.wake(remembered());

// Holds the open chat and keeps it true to the events of window.chat. The state is also kept outside
// React, because two events can come before it draws and the second one needs what the first changed.
function startChat(draw: (state: ChatState) => void) {
  const drafts = new Map<string, string>();
  let woken = remembered();   // wakeRemembered() has asked for it
  let state: ChatState = {
    chats: [], models: [], status: "waking", openId: "", isPrivate: false, lock: "unknown", lines: [], count: 0, writing: null,
    model: remembered(), thread: 0,
  };
  const change = (next: Partial<ChatState>) => draw(state = { ...state, ...next });
  // Where the open chat's draft is kept. Dictated words can come back after another chat is opened.
  let home = { slot: "new" };
  let made = 0;               // line keys given out

  const changeWritten = (edit: (line: Line) => Line) => {
    const { key } = state.writing!;
    change({ lines: state.lines.map((line) => (line.key === key ? edit(line) : line)) });
  };
  const isWriting = (id: string) => state.writing?.id === id;

  const lineOf = (line: SavedLine, isNew: boolean, key = `line-${made++}`): Line =>
    ({ steps: [], files: [], text: "", ...line, key, isNew });

  function modelFor(): ChatModel | undefined {
    const local = state.models.find((m) => m.local);
    return state.isPrivate ? local : state.models.find((m) => m.id === state.model) ?? local;
  }

  // `typed` goes into the new chat's field when that one is empty.
  function startOver(isPrivate = state.isPrivate, typed = "") {
    if (!isPrivate && state.isPrivate) window.chat.lock();
    window.chat.open("");
    home = { slot: isPrivate ? "new private" : "new" };
    if (typed && !drafts.has(home.slot)) drafts.set(home.slot, typed);
    change({ openId: "", isPrivate, lines: [], count: 0, writing: null, model: remembered(), thread: state.thread + 1 });
  }

  // `replyId` is the reply still being written in it, "" when there is none.
  function show(chat: SavedChat, replyId: string) {
    const isSame = chat.id === state.openId, had = isSame ? state.lines.length : chat.lines.length;
    if (!isSame) home = { slot: chat.id };
    if (!isSame) state = { ...state, thread: state.thread + 1, model: chat.model ?? "" };
    const lines = chat.lines.map((line, i) => lineOf(line, i >= had, isSame ? state.lines[i]?.key : undefined));
    const last = lines.at(-1);
    change({
      openId: chat.id, isPrivate: !!chat.private, lines, count: lines.length,
      writing: replyId && last ? { id: replyId, key: last.key } : null,
    });
  }

  function send(text: string) {
    if (!text || state.writing) return;
    const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    const model = modelFor()?.id ?? (state.isPrivate ? LOCAL_MODEL : state.model);
    const asked = lineOf({ who: "you", text }, true), reply = lineOf({ who: "sunday", place: window.chat.place }, true);
    change({ lines: [...state.lines, asked, reply], count: state.count + 2, writing: { id, key: reply.key } });
    window.chat.send(id, text, state.openId, state.isPrivate, model);
  }

  function finish(id: string, trouble?: Trouble) {
    if (!isWriting(id)) return;
    const { key } = state.writing!;
    if (trouble) changeWritten((line) => ({ ...line, trouble }));
    const lines = state.lines.filter((line) => line.key !== key || line.trouble || line.text || line.steps.length);
    change({ lines, writing: null, count: trouble === "unsent" ? state.count - 2 : state.count });
  }

  // Nothing of the private chats stays on the page once they are locked.
  function relock(lock: Lock) {
    const wasOpen = state.lock === "open";
    change({ lock });
    if (!wasOpen || lock === "open") return;
    if (state.isPrivate) drafts.delete(home.slot);
    for (const slot of ["new private", ...state.chats.filter((c) => c.private).map((c) => c.id)]) drafts.delete(slot);
    change({ chats: state.chats.filter((c) => !c.private) });
    if (state.isPrivate) startOver(true);
  }

  function listen() {
    window.chat.onLock(relock);
    window.chat.onOpened(show);
    window.chat.onStarted((id, chatId) => {
      if (!isWriting(id)) return;
      const draft = drafts.get(home.slot);
      drafts.delete(home.slot);
      home.slot = chatId;
      change({ openId: chatId });
      if (draft) drafts.set(chatId, draft);
    });
    window.chat.onToken((id, token) => { if (isWriting(id)) changeWritten((line) => ({ ...line, text: line.text + token })); });
    window.chat.onStep((id, label) => { if (isWriting(id)) changeWritten((line) => ({ ...line, steps: [...line.steps, label] })); });
    window.chat.onFile((id, file) => {
      if (isWriting(id)) changeWritten((line) => (line.files.includes(file) ? line : { ...line, files: [...line.files, file] }));
    });
    window.chat.onDone((id) => finish(id));
    window.chat.onError(finish);
    window.chat.onList((chats, models = []) => {
      const wasListed = state.chats.some((c) => c.id === state.openId);
      change({ chats, models });
      const open = chats.find((c) => c.id === state.openId);
      // The open chat was deleted, or went on, on another device.
      if (!open) {
        if (!wasListed) return;
        const typed = drafts.get(home.slot);
        drafts.delete(home.slot);
        startOver(state.isPrivate, typed);
      } else if (!state.writing && (open.writing || open.lines !== state.count)) window.chat.open(open.id);
    });
    // A word this window doesn't know leaves the last one standing.
    window.chat.onStatus((status) => { if (STATUSES.includes(status)) change({ status }); });
  }

  return {
    state, listen, startOver, send, modelFor,
    // The local model is loaded while the message is typed. No name means the local one.
    wake: ({ id, local }: ChatModel) => {
      if (id !== woken && (woken || !local)) window.chat.wake(id);
      woken = id;
    },
    stop: () => { if (state.writing) window.chat.stop(state.writing.id); },
    open: (id: string) => { if (id !== state.openId) window.chat.open(id); },
    remove: async (id: string) => {
      if (!await window.chat.remove(id)) return;
      drafts.delete(id);
      if (id === state.openId) startOver();
    },
    reveal: (file: string) => window.chat.reveal(state.openId, file),
    // Holds for the next message, and for new chats from now on. A private chat has nothing to pick.
    pick: (model: string) => { if (state.isPrivate) return; localStorage.setItem("model", model); change({ model }); },
    // Asks again what the line in trouble was the answer to. A message that never arrived is taken
    // back first, because the saved chat doesn't have it.
    retry: (line: Line) => {
      const at = state.lines.findIndex((l) => l.key === line.key), asked = state.lines[at - 1];
      if (state.writing || asked?.who !== "you") return;
      if (line.trouble === "unsent") change({ lines: state.lines.filter((l) => l !== asked && l.key !== line.key) });
      send(asked.text);
    },
    draft: (): Draft => {
      const own = home;
      return {
        key: String(state.thread),
        text: drafts.get(own.slot) ?? "",
        keep: (text) => { if (text) drafts.set(own.slot, text); else drafts.delete(own.slot); },
        slot: () => own.slot,
      };
    },
  };
}

export function useChat() {
  const [chat, setChat] = useState<{ state: ChatState; acts: ReturnType<typeof startChat> }>(() => {
    const acts = startChat((state) => setChat({ state, acts }));
    return { state: acts.state, acts };
  });
  const { state, acts } = chat;
  useEffect(acts.listen, [acts]);

  const model = acts.modelFor();
  useEffect(() => { if (model) acts.wake(model); }, [acts, model]);

  const draft = useMemo(acts.draft, [acts, state.thread]);
  const title = state.chats.find((c) => c.id === state.openId)?.title ?? (state.isPrivate ? "New Private Chat" : "New Chat");
  return { ...state, ...acts, state: undefined, model, draft, title };
}
