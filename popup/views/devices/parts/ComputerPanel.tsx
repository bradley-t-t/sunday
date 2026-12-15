import { Lock, Minus, Moon, MonitorOff, Plus, Power, RotateCw, Sunrise, Volume2, VolumeX } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import type { Device, DeviceStatus, DeviceTool } from "@/models/devices/Device";
import { RemoteKey } from "./RemoteKey";

interface ComputerPanelProps {
  device: Device;
  status?: DeviceStatus;
  busy: string;
  onRun: (tool: DeviceTool, args?: Record<string, unknown>, label?: string) => void;
}

const SURE_MS = 4000;            // how long a second press of Restart or Shut Down counts
const ACTIONS = [
  ["wake", "Wake", Sunrise], ["lock", "Lock", Lock], ["screen_off", "Screen Off", MonitorOff],
  ["sleep", "Sleep", Moon], ["restart", "Restart", RotateCw], ["shutdown", "Shut Down", Power],
] as const;
const ASK_TWICE = ["restart", "shutdown"];

// What a computer said about itself, as short facts.
function facts(s?: DeviceStatus): [string, string][] {
  if (!s || s.ok === false) return [];
  const out: [string, string][] = [];
  if (s.battery) out.push(["Battery", s.battery.replace(/;.*/, "")]);
  if (s.volume != null) out.push(["Volume", `${s.volume}${s.muted ? ", muted" : ""}`]);
  if (s.front_app) out.push(["In Front", s.front_app]);
  if (s.signed_in != null) out.push(["Signed In", s.signed_in ? "Yes" : "No"]);
  if (s.locked != null) out.push(["Locked", s.locked ? "Yes" : "No"]);
  if (s.uptime) out.push(["Up", s.uptime]);
  else if (s.uptime_hours != null) out.push(["Up", `${Math.round(s.uptime_hours)} hours`]);
  return out;
}

export function ComputerPanel({ device, status, busy, onRun }: ComputerPanelProps) {
  const [sure, setSure] = useState("");
  const [target, setTarget] = useState("");
  const [message, setMessage] = useState("");
  const [level, setLevel] = useState<number | null>(null);

  useEffect(() => { if (!sure) return; const t = window.setTimeout(() => setSure(""), SURE_MS); return () => window.clearTimeout(t); }, [sure]);
  useEffect(() => { setLevel(status?.volume != null && !isNaN(Number(status.volume)) ? Number(status.volume) : null); }, [status?.volume]);

  const power = (action: string) => {
    if (ASK_TWICE.includes(action) && sure !== action) return setSure(action);
    setSure("");
    onRun("set_power", { action }, "power");
  };
  const submit = (tool: DeviceTool, key: string, value: string, clear: () => void) => (e: FormEvent) => {
    e.preventDefault();
    if (!value.trim()) return;
    onRun(tool, { [key]: value.trim() }, tool);
    clear();
  };

  return (
    <div className="mx-auto flex w-full max-w-[440px] flex-col gap-7 pb-10">
      <div className="min-w-0">
        <h1 className="truncate text-[22px] leading-tight font-medium tracking-tight">{device.name}</h1>
        <p className="text-row text-soft">{status ? status.say : "Asking it how it is"}</p>
      </div>

      {facts(status).length > 0 && (
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 rounded-card border border-edge p-4">
          {facts(status).map(([k, v]) => (
            <div key={k} className="min-w-0">
              <dt className="text-label text-soft">{k}</dt>
              <dd className="truncate text-row font-medium">{v}</dd>
            </div>
          ))}
        </dl>
      )}

      <section>
        <h2 className="pb-2 text-label font-medium text-soft">Power</h2>
        <div className="grid grid-cols-3 gap-2">
          {ACTIONS.map(([action, label, Icon]) => (
            <RemoteKey key={action} shape="wide" label={label} disabled={busy === "power"} onClick={() => power(action)}
              className={sure === action ? "bg-trouble text-ground hover:bg-trouble" : "justify-start"}>
              <Icon strokeWidth={1.75} />{sure === action ? "Press Again" : label}
            </RemoteKey>
          ))}
        </div>
      </section>

      <section>
        <h2 className="pb-2 text-label font-medium text-soft">Volume</h2>
        <div className="flex items-center gap-2">
          <RemoteKey label="Mute" onClick={() => onRun("set_volume", { action: status?.muted ? "unmute" : "mute" }, "volume")}>
            {status?.muted ? <VolumeX strokeWidth={1.75} /> : <Volume2 strokeWidth={1.75} />}
          </RemoteKey>
          <RemoteKey label="Volume Down" onClick={() => onRun("set_volume", { action: "down", amount: 6 }, "volume")}><Minus strokeWidth={1.75} /></RemoteKey>
          {level != null && (
            <input type="range" min={0} max={100} value={level} aria-label="Volume" onChange={(e) => setLevel(Number(e.target.value))}
              onPointerUp={() => onRun("set_volume", { action: "set", amount: level }, "volume")} onKeyUp={() => onRun("set_volume", { action: "set", amount: level }, "volume")}
              className="no-drag h-1 min-w-0 flex-1 accent-(--ink)" />
          )}
          <RemoteKey label="Volume Up" onClick={() => onRun("set_volume", { action: "up", amount: 6 }, "volume")}><Plus strokeWidth={1.75} /></RemoteKey>
        </div>
      </section>

      <form onSubmit={submit("open", "target", target, () => setTarget(""))}>
        <h2 className="pb-2 text-label font-medium text-soft">Open</h2>
        <div className="flex gap-2">
          <input value={target} onChange={(e) => setTarget(e.target.value)} placeholder="An app or a web address" aria-label="An app or a web address to open"
            className="h-11 min-w-0 flex-1 rounded-full border border-edge bg-transparent px-4 text-row outline-none placeholder:text-soft focus:border-soft" />
          <RemoteKey shape="wide" label="Open It" type="submit" disabled={!target.trim()}>Open</RemoteKey>
        </div>
      </form>

      <form onSubmit={submit("show_message", "message", message, () => setMessage(""))}>
        <h2 className="pb-2 text-label font-medium text-soft">Message</h2>
        <div className="flex gap-2">
          <input value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Put a message on its screen" aria-label="A message for its screen"
            className="h-11 min-w-0 flex-1 rounded-full border border-edge bg-transparent px-4 text-row outline-none placeholder:text-soft focus:border-soft" />
          <RemoteKey shape="wide" label="Show It" type="submit" disabled={!message.trim()}>Show</RemoteKey>
        </div>
      </form>
    </div>
  );
}
