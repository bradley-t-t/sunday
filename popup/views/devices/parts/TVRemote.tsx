import { ArrowLeft, Captions, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Ellipsis, FastForward, House, Info, ListVideo, Minus, Pause, Play, Plus, Power, Rewind, RotateCcw, Search, Settings, SquareArrowRightEnter, VolumeX } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import type { Device, DeviceApp, DeviceStatus, DeviceTool } from "@/models/devices/Device";
import { cn } from "@/utils/classes/ClassNameUtility";
import { RemoteKey } from "./RemoteKey";

interface TVRemoteProps {
  device: Device;
  status?: DeviceStatus;
  apps?: DeviceApp[] | string;
  busy: string;
  onRun: (tool: DeviceTool, args?: Record<string, unknown>, label?: string) => void;
  onApps: () => void;
}

type Extra = [key: string, label: string, Icon: typeof Info];
// The buttons a kind of TV has beyond the ones every TV has.
const EXTRAS: Record<string, Extra[]> = {
  roku: [["search", "Search", Search], ["replay", "Instant Replay", RotateCcw], ["info", "Options", Ellipsis]],
  webos: [["inputs", "Inputs", SquareArrowRightEnter], ["menu", "Settings", Settings], ["guide", "Guide", ListVideo], ["captions", "Captions", Captions]],
};
// The keyboard, while nothing is being typed in.
const KEYBOARD: Record<string, string> = {
  ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "select", Escape: "back",
  Backspace: "back", " ": "play", h: "home", "+": "volumeup", "=": "volumeup", "-": "volumedown", m: "mute",
};
const isInput = (a: DeviceApp) => a.type === "tvin" || a.type === "input";

export function TVRemote({ device, status, apps, busy, onRun, onApps }: TVRemoteProps) {
  const press = (key: string, label = key) => onRun("press_keys", { keys: [key] }, label);
  const isOn = status?.power === "on";
  const [text, setText] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => { if (!apps) onApps(); }, [apps, onApps]);
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).closest("input, textarea")) return;
      const key = KEYBOARD[e.key];
      if (!key) return;
      e.preventDefault();
      press(key);
    };
    window.addEventListener("keydown", down);
    return () => window.removeEventListener("keydown", down);
  });

  const type = (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    onRun("type_text", { text }, "type");
    setText("");
  };
  const show = (e: FormEvent) => {
    e.preventDefault();
    if (!message.trim()) return;
    onRun("show_message", { message }, "message");
    setMessage("");
  };
  const list = Array.isArray(apps) ? apps : [];
  const ordered = [...list.filter(isInput), ...list.filter((a) => !isInput(a))];

  return (
    <div className="mx-auto flex w-full max-w-[400px] flex-col items-center gap-6 pb-10">
      <div className="flex w-full items-center justify-between gap-4">
        <div className="min-w-0">
          <h1 className="truncate text-[22px] leading-tight font-medium tracking-tight">{device.name}</h1>
          <p className="truncate text-row text-soft">{status ? status.say : "Asking it how it is"}</p>
        </div>
        <RemoteKey label={isOn ? "Turn Off" : "Turn On"} disabled={busy === "power"} onClick={() => onRun("set_power", { action: isOn ? "off" : "on" }, "power")}
          className={cn(isOn && "bg-ink text-ground hover:bg-ink hover:opacity-85")}>
          <Power strokeWidth={2} />
        </RemoteKey>
      </div>

      <div className="flex gap-3">
        <RemoteKey label="Back" onClick={() => press("back")}><ArrowLeft strokeWidth={1.75} /></RemoteKey>
        <RemoteKey label="Home" onClick={() => press("home")}><House strokeWidth={1.75} /></RemoteKey>
        <RemoteKey label="Mute" onClick={() => press("mute")}><VolumeX strokeWidth={1.75} /></RemoteKey>
      </div>

      <div className="relative size-56 overflow-hidden rounded-full bg-well">
        <RemoteKey shape="pad" label="Up" onClick={() => press("up")} className="absolute inset-x-16 top-0 h-16"><ChevronUp strokeWidth={1.75} /></RemoteKey>
        <RemoteKey shape="pad" label="Down" onClick={() => press("down")} className="absolute inset-x-16 bottom-0 h-16"><ChevronDown strokeWidth={1.75} /></RemoteKey>
        <RemoteKey shape="pad" label="Left" onClick={() => press("left")} className="absolute inset-y-16 left-0 w-16"><ChevronLeft strokeWidth={1.75} /></RemoteKey>
        <RemoteKey shape="pad" label="Right" onClick={() => press("right")} className="absolute inset-y-16 right-0 w-16"><ChevronRight strokeWidth={1.75} /></RemoteKey>
        <button type="button" aria-label="OK" onClick={() => press("select", "ok")}
          className="no-drag absolute inset-16 rounded-full border border-edge bg-raised text-row font-medium transition-[scale] duration-150 active:scale-95">OK</button>
      </div>

      <div className="flex gap-3">
        <RemoteKey label="Rewind" onClick={() => press("rewind")}><Rewind strokeWidth={1.75} /></RemoteKey>
        {/* A Roku's play key plays and pauses; the LG has one of each. */}
        <RemoteKey label={device.kind === "roku" ? "Play or Pause" : "Play"} onClick={() => press("play")}><Play strokeWidth={1.75} /></RemoteKey>
        {device.kind !== "roku" && <RemoteKey label="Pause" onClick={() => press("pause")}><Pause strokeWidth={1.75} /></RemoteKey>}
        <RemoteKey label="Fast Forward" onClick={() => press("fastforward")}><FastForward strokeWidth={1.75} /></RemoteKey>
      </div>

      <div className="flex w-full justify-center gap-6">
        <Rocker label="Volume" onUp={() => press("volumeup")} onDown={() => press("volumedown")} />
        <Rocker label="Channel" onUp={() => press("channelup")} onDown={() => press("channeldown")} />
      </div>

      <div className="flex flex-wrap justify-center gap-3">
        {(EXTRAS[device.kind] || []).map(([key, label, Icon]) => (
          <RemoteKey key={key} label={label} onClick={() => press(key)}><Icon strokeWidth={1.75} /></RemoteKey>
        ))}
      </div>

      <form onSubmit={type} className="flex w-full gap-2">
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type on the TV" aria-label="Type on the TV"
          className="h-11 min-w-0 flex-1 rounded-full border border-edge bg-transparent px-4 text-row outline-none placeholder:text-soft focus:border-soft" />
        <RemoteKey shape="wide" label="Send the Words" type="submit" disabled={!text.trim()}>Send</RemoteKey>
      </form>

      {device.kind === "webos" && (
        <form onSubmit={show} className="flex w-full gap-2">
          <input value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Put a message on the TV" aria-label="A message for the TV"
            className="h-11 min-w-0 flex-1 rounded-full border border-edge bg-transparent px-4 text-row outline-none placeholder:text-soft focus:border-soft" />
          <RemoteKey shape="wide" label="Show It" type="submit" disabled={!message.trim()}>Show</RemoteKey>
        </form>
      )}

      <section className="w-full">
        <h2 className="pb-2 text-label font-medium text-soft">Apps and Inputs</h2>
        {typeof apps === "string" && <p className="text-row text-soft">{apps}</p>}
        {!apps && <p className="text-row text-soft">Asking the TV</p>}
        <div className="flex flex-wrap gap-2">
          {ordered.map((a) => (
            <button key={a.id} type="button" onClick={() => onRun("open", { target: a.name.replace(/ /g, " ") }, "open")}
              className={cn("no-drag max-w-full truncate rounded-full border border-edge px-3.5 py-1.5 text-row transition-colors duration-150 hover:bg-well",
                status?.app === a.name.replace(/ /g, " ") && "border-ink")}>
              {a.name.replace(/ /g, " ")}
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}

// Two keys stacked, the way a remote's volume and channel keys are.
function Rocker({ label, onUp, onDown }: { label: string; onUp: () => void; onDown: () => void }) {
  return (
    <div className="flex flex-col items-center overflow-hidden rounded-full bg-well">
      <RemoteKey shape="pad" label={`${label} Up`} onClick={onUp} className="h-14 w-16"><Plus strokeWidth={1.75} /></RemoteKey>
      <span className="text-label text-soft">{label}</span>
      <RemoteKey shape="pad" label={`${label} Down`} onClick={onDown} className="h-14 w-16"><Minus strokeWidth={1.75} /></RemoteKey>
    </div>
  );
}
