import type { ChatModel, ChatSummary, Lock, Place, SavedChat, Status, Trouble } from "./Chat";

// What services/bridges/ChatBridgeService.js gives the page as window.chat.
export interface ChatBridge {
  platform: string;
  place: Place;
  send(id: string, text: string, chatId: string, isPrivate: boolean, model?: string): void;
  stop(id: string): void;
  wake(model: string): void;
  close(): void;
  reveal(chatId: string, file: string): void;
  open(id: string): void;
  remove(id: string): Promise<boolean>;
  unlock(passphrase: string): Promise<"" | "wrong" | "failed">;
  lock(): void;
  onLock(fn: (lock: Lock) => void): void;
  onOpened(fn: (chat: SavedChat, replyId: string) => void): void;
  onList(fn: (chats: ChatSummary[], models?: ChatModel[]) => void): void;
  onStarted(fn: (id: string, chatId: string) => void): void;
  onToken(fn: (id: string, token: string) => void): void;
  onStep(fn: (id: string, label: string) => void): void;
  onFile(fn: (id: string, file: string) => void): void;
  onDone(fn: (id: string) => void): void;
  onError(fn: (id: string, why: Trouble) => void): void;
  onStatus(fn: (status: Status) => void): void;
  micAccess(): Promise<boolean>;
  dictating(on: boolean): void;
  dictate(wav: ArrayBuffer): Promise<{ text: string }>;
}

declare global {
  interface Window { chat: ChatBridge }
}
