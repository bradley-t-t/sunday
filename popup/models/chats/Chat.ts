export type Place = "mac" | "pc" | "core";
export type Trouble = "unreachable" | "failed" | "unsent" | "signedOut" | "limit";
export const STATUSES = ["ready", "waking", "unreachable"] as const;
export type Status = (typeof STATUSES)[number];

// The private chats' lock: `new` until they are given a passphrase, `unknown` until the Core has said.
export type Lock = "unknown" | "new" | "locked" | "open";

export interface ChatModel {
  id: string;
  name: string;
  detail: string;
  local: boolean;
}

// The local model's id, for before the list of models has come.
export const LOCAL_MODEL = "sunday";

export interface Line {
  key: string;              // stays the same while the line is on screen
  isNew: boolean;           // came in while the chat was open, not read from a saved one
  who: "you" | "sunday";
  text: string;
  steps: string[];
  files: string[];
  place?: Place;            // the computer that wrote it, the only one that can show its files
  trouble?: Trouble;
}

// A chat as the list has it. `lines` is how many it holds.
export interface ChatSummary {
  id: string;
  title: string;
  updated: number;
  private: boolean;
  writing: boolean;
  lines: number;
  model?: string;
}

export type SavedLine = Partial<Omit<Line, "key" | "isNew">> & Pick<Line, "who">;

export interface SavedChat {
  id: string;
  title: string;
  private: boolean;
  lines: SavedLine[];
  model?: string;
}

// What is typed and not sent yet. `key` changes when another chat is opened or a new one is started,
// and stays the same when a new chat is given its id.
export interface Draft {
  key: string;
  text: string;
  keep: (text: string) => void;
  slot: () => string;       // where it is kept: the same again when its chat is opened again
}

export type Activity = "resting" | "thinking" | "writing" | "dictating";
