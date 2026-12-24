import { ArrowLeft, Captions, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Ellipsis, FastForward, House, ListVideo, Minus, Pause, Play, Plus, Power, Rewind, RotateCcw, Search, Settings, SquareArrowRightEnter, VolumeX } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import type { Failed } from "@/hooks/devices/useDevices";
import type { Device, DeviceApp, DeviceStatus, DeviceTool } from "@/models/devices/Device";
import { cn } from "@/utils/classes/ClassNameUtility";
import { RemoteKey } from "./RemoteKey";

interface TVRemoteProps {
  device: Device;
  status?: DeviceStatus;
  apps?: DeviceApp[] | string;
  failed: Failed | null;
  onPress: (key: string) => void;
  onRun: (tool: DeviceTool, args?: Record<string, unknown>) => void;
  onApps: () => void;
}

type Key = [key: string, label: string, Icon: typeof Search];
// The buttons a kind of TV has beyond the ones every TV has: by the d-pad, and under the playback keys.
const TOP: Record<string, Key> = { roku: ["info", "Options", Ellipsis], webos: ["menu", "Settings", Settings] };
const EXTRAS: Record<string, Key[]> = {
  roku: [["search", "Search", Search], ["replay", "Instant Replay", RotateCcw]],
  webos: [["inputs", "Inputs", SquareArrowRightEnter], ["guide", "Guide", ListVideo], ["captions", "Captions", Captions]],
};
// The keyboard, while nothing is being typed in.
const KEYBOARD: Record<string, string> = {
  ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "select", Escape: "back",
  Backspace: "back", " ": "play", h: "home", "+": "volumeup", "=": "volumeup", "-": "volumedown", m: "mute",
};
const LIT_MS = 180;              // how long a side of the d-pad stays lit after a press
const isInput = (a: DeviceApp) => a.type === "tvin" || a.type === "input";
const named = (a: DeviceApp) => a.name.replace(/ /g, " ");

export function TVRemote({ device, status, apps, failed, onPress, onRun, onApps }: TVRemoteProps) {
  const isOn = status?.power === "on";
  const [lit, setLit] = useState("");
  const hasFailed = (key: string) => failed?.tool === "press_keys" && failed.key === key && Date.now() - failed.at < 1000;
  const press = (key: string) => {
    onPress(key);
    setLit(key);
  };

  useEffect(() => { if (!lit) return; const t = window.setTimeout(() => setLit(""), LIT_MS); return () => window.clearTimeout(t); }, [lit]);
  useEffect(() => { if (!apps) onApps(); }, [apps, onApps]);
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      const on = e.target as HTMLElement;
      if (e.metaKey || e.ctrlKey || e.altKey || on.closest("input, textarea")) return;
      // Return and Space on a focused key press that key, not OK or play.
      if ((e.key === "Enter" || e.key === " ") && on.closest("button")) return;
      const key = KEYBOARD[e.key];
      if (!key) return;
      e.preventDefault();
      press(key);
    };
    window.addEventListener("keydown", down);
    return () => window.removeEventListener("keydown", down);
  });

  const key = (k: string, label: string, Icon: typeof Search, hint?: string, repeats?: boolean) => (
    <RemoteKey label={label} hint={hint} repeats={repeats} failed={hasFailed(k)} onPress={() => press(k)}><Icon strokeWidth={1.75} /></RemoteKey>
  );
  const top = TOP[device.kind];

  return (
    <div className="grid w-full grid-cols-1 gap-x-10 gap-y-6 @[50rem]:grid-cols-[minmax(0,22rem)_minmax(0,1fr)] @[50rem]:items-start">
      <section aria-label="Remote" className="mx-auto flex w-full max-w-88 flex-col items-center gap-5 rounded-[2.25rem] border border-edge bg-panel px-[clamp(16px,6cqw,28px)] py-6 shadow-lift [--key:clamp(44px,12.5cqw,52px)] @[50rem]:[--key:52px]">
        <div className="flex w-full items-center justify-between">
          <RemoteKey label={isOn ? "Turn Off" : "Turn On"} lit={isOn} failed={failed?.tool === "set_power" && Date.now() - failed.at < 1000}
            onPress={() => onRun("set_power", { action: isOn ? "off" : "on" })}>
            <Power strokeWidth={2.25} />
          </RemoteKey>
          {key("mute", "Mute", VolumeX, "M")}
        </div>

        <div className="flex w-full justify-between">
          {key("back", "Back", ArrowLeft, "Esc")}
          {key("home", "Home", House, "H")}
          {top ? key(top[0], top[1], top[2]) : <span className="size-(--key)" />}
        </div>

        <DPad lit={lit} failed={failed} onPress={press} />

        <div className="flex w-full justify-between">
          {key("rewind", "Rewind", Rewind, undefined, true)}
          {/* A Roku's play key plays and pauses; the LG has one of each. */}
          {device.kind === "roku" ? (
            <RemoteKey label="Play or Pause" hint="Space" failed={hasFailed("play")} onPress={() => press("play")}>
              <span className="flex items-center"><Play strokeWidth={1.75} className="-mr-1" /><Pause strokeWidth={1.75} /></span>
            </RemoteKey>
          ) : <>{key("play", "Play", Play, "Space")}{key("pause", "Pause", Pause)}</>}
          {key("fastforward", "Fast Forward", FastForward, undefined, true)}
        </div>

        <div className="flex w-full items-stretch justify-between gap-3">
          <Rocker label="Volume" up="volumeup" down="volumedown" hint={["+", "-"]} onPress={press} />
          <div className="flex flex-col items-center justify-center gap-3">
            {(EXTRAS[device.kind] || []).slice(0, 2).map(([k, label, Icon]) => <span key={k}>{key(k, label, Icon)}</span>)}
          </div>
          <Rocker label="Channel" up="channelup" down="channeldown" onPress={press} />
        </div>
        {(EXTRAS[device.kind] || []).length > 2 && (
          <div className="flex w-full justify-center gap-3">
            {(EXTRAS[device.kind] || []).slice(2).map(([k, label, Icon]) => <span key={k}>{key(k, label, Icon)}</span>)}
          </div>
        )}
      </section>

      <div className="flex min-w-0 flex-col gap-6">
        <Apps apps={apps} current={status?.app} onOpen={(name) => onRun("open", { target: name })} />
        <Words placeholder="Type on the TV" label="Send the Words" button="Send" onSend={(text) => onRun("type_text", { text })} />
        {device.kind === "webos" && (
          <Words placeholder="Put a message on the TV" label="Show It" button="Show" onSend={(message) => onRun("show_message", { message })} />
        )}
      </div>
    </div>
  );
}

// The ring of four arrows round OK. Each quarter is its own button, cut to its wedge, and the side
// pressed lights from the edge in.
function DPad({ lit, failed, onPress }: { lit: string; failed: Failed | null; onPress: (key: string) => void }) {
  const sides: [string, string, typeof ChevronUp, string, string][] = [
    ["up", "Up", ChevronUp, "polygon(0 0,100% 0,50% 50%)", "items-start pt-[9%]"],
    ["right", "Right", ChevronRight, "polygon(100% 0,100% 100%,50% 50%)", "justify-end pr-[9%]"],
    ["down", "Down", ChevronDown, "polygon(0 100%,100% 100%,50% 50%)", "items-end pb-[9%]"],
    ["left", "Left", ChevronLeft, "polygon(0 0,0 100%,50% 50%)", "justify-start pl-[9%]"],
  ];
  return (
    <div className="relative aspect-square w-[min(100%,15.5rem)] rounded-full bg-well [--glow:color-mix(in_oklab,var(--ink)_14%,transparent)]">
      {sides.map(([k, label, Icon, cut, place]) => (
        <RemoteKey key={k} shape="bare" label={label} hint={label === "Up" ? "Arrow keys" : undefined} repeats onPress={() => onPress(k)}
          failed={failed?.tool === "press_keys" && failed.key === k && Date.now() - failed.at < 1000}
          style={{ clipPath: cut }}
          className={cn("absolute inset-0 flex rounded-full text-soft hover:text-ink active:scale-100 active:bg-transparent", place,
            "bg-[radial-gradient(circle_at_var(--at),var(--glow),transparent_55%)] bg-position-[var(--at)] bg-no-repeat transition-[background-size,color] duration-200",
            k === "up" && "[--at:50%_0%]", k === "right" && "[--at:100%_50%]", k === "down" && "[--at:50%_100%]", k === "left" && "[--at:0%_50%]",
            lit === k ? "bg-size-[100%_100%] text-ink" : "bg-size-[0%_0%] active:bg-size-[100%_100%] active:text-ink")}>
          <Icon strokeWidth={2} />
        </RemoteKey>
      ))}
      <RemoteKey label="OK" hint="Return" failed={failed?.tool === "press_keys" && failed.key === "select" && Date.now() - failed.at < 1000} onPress={() => onPress("select")}
        className={cn("absolute inset-[29%] size-auto rounded-full border border-edge bg-raised text-row font-semibold tracking-wide shadow-lift hover:bg-raised",
          lit === "select" && "scale-[.95] bg-ground")}>
        OK
      </RemoteKey>
    </div>
  );
}

// Two keys stacked in one long pill, the way a remote's volume and channel keys are. Held, they repeat.
function Rocker({ label, up, down, hint, onPress }: { label: string; up: string; down: string; hint?: [string, string]; onPress: (key: string) => void }) {
  return (
    <div className="flex w-(--key) flex-col items-center overflow-hidden rounded-full bg-well">
      <RemoteKey shape="bare" label={`${label} Up`} hint={hint?.[0]} repeats onPress={() => onPress(up)} className="h-[calc(var(--key)*1.15)] w-full"><Plus strokeWidth={2} /></RemoteKey>
      <span className="py-0.5 text-[10.5px] font-medium tracking-wider text-soft uppercase">{label === "Volume" ? "Vol" : "Ch"}</span>
      <RemoteKey shape="bare" label={`${label} Down`} hint={hint?.[1]} repeats onPress={() => onPress(down)} className="h-[calc(var(--key)*1.15)] w-full"><Minus strokeWidth={2} /></RemoteKey>
    </div>
  );
}

// The TV's apps and inputs as tiles, the inputs first, with the one it's on outlined.
function Apps({ apps, current, onOpen }: { apps?: DeviceApp[] | string; current?: string | null; onOpen: (name: string) => void }) {
  const list = Array.isArray(apps) ? apps : [];
  const ordered = [...list.filter(isInput), ...list.filter((a) => !isInput(a))];
  return (
    <Section title="Apps and Inputs">
      {typeof apps === "string" && <p className="text-row text-soft">{apps}</p>}
      {!apps && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))] gap-2" aria-hidden>
          {Array.from({ length: 6 }, (_, i) => <span key={i} className="h-14 animate-pulse rounded-card bg-well" />)}
        </div>
      )}
      {ordered.length > 0 && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))] gap-2">
          {ordered.map((a) => {
            const name = named(a), isCurrent = current === name;
            return (
              <button key={a.id} type="button" onClick={() => onOpen(name)} aria-current={isCurrent}
                className={cn("no-drag flex h-14 min-w-0 flex-col items-start justify-center rounded-card border px-3 text-left transition-[background-color,border-color,scale] duration-150 active:scale-[.97]",
                  isCurrent ? "border-sunday bg-well" : "border-edge hover:bg-well")}>
                <span className="w-full truncate text-row font-medium">{name}</span>
                <span className="text-label text-soft">{isCurrent ? "On Now" : isInput(a) ? "Input" : "App"}</span>
              </button>
            );
          })}
        </div>
      )}
    </Section>
  );
}

// A line of words sent to the device.
export function Words({ placeholder, label, button, onSend }: { placeholder: string; label: string; button: string; onSend: (text: string) => void }) {
  const [text, setText] = useState("");
  const send = (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    onSend(text.trim());
    setText("");
  };
  return (
    <form onSubmit={send} className="flex w-full gap-2">
      <input value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        className="no-drag h-11 min-w-0 flex-1 rounded-full border border-edge bg-transparent px-4 text-row outline-none placeholder:text-soft focus:border-soft" />
      <button type="submit" aria-label={label} disabled={!text.trim()}
        className="no-drag h-11 shrink-0 rounded-full bg-sunday px-5 text-row font-medium text-ground transition-[opacity,scale] duration-150 active:scale-95 disabled:opacity-25">
        {button}
      </button>
    </form>
  );
}

export function Section({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="flex flex-col gap-2.5">
      <div className="flex items-baseline justify-between">
        <h2 className="text-label font-medium text-soft">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}
