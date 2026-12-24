import { Battery, BatteryCharging, Laptop, Lock, Minus, Monitor, MonitorOff, Moon, Plus, Power, RotateCw, Sunrise, Volume2, VolumeX } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Failed } from "@/hooks/devices/useDevices";
import type { Device, DeviceStatus, DeviceTool } from "@/models/devices/Device";
import { cn } from "@/utils/classes/ClassNameUtility";
import { RemoteKey } from "./RemoteKey";
import { Section, Words } from "./TVRemote";

interface ComputerPanelProps {
  device: Device;
  status?: DeviceStatus;
  failed: Failed | null;
  onRun: (tool: DeviceTool, args?: Record<string, unknown>) => void;
}

const SURE_MS = 4000;            // how long a second press of Restart or Shut Down counts
const SLIDE_MS = 250;            // while the volume is dragged, it is sent at most this often
const ACTIONS = [
  ["wake", "Wake", Sunrise], ["lock", "Lock", Lock], ["screen_off", "Screen Off", MonitorOff],
  ["sleep", "Sleep", Moon], ["restart", "Restart", RotateCw], ["shutdown", "Shut Down", Power],
] as const;
const ASK_TWICE = ["restart", "shutdown"];

// What a computer said about itself, as short facts.
function facts(s?: DeviceStatus): [string, string][] {
  if (!s || s.ok === false) return [];
  const out: [string, string][] = [];
  if (s.front_app) out.push(["In Front", s.front_app]);
  if (s.signed_in != null) out.push(["Signed In", s.signed_in ? "Yes" : "No"]);
  if (s.locked != null) out.push(["Locked", s.locked ? "Yes" : "No"]);
  if (s.uptime) out.push(["Up", s.uptime]);
  else if (s.uptime_hours != null) out.push(["Up", s.uptime_hours >= 48 ? `${Math.round(s.uptime_hours / 24)} days` : `${Math.round(s.uptime_hours)} hours`]);
  return out;
}

// The battery's level and whether it's charging, from a line like "18%; discharging".
function battery(s?: DeviceStatus): { level: number; charging: boolean } | null {
  const m = s?.battery?.match(/(\d+)%/);
  return m ? { level: Number(m[1]), charging: /;\s*(charging|charged|AC)/i.test(s!.battery!) } : null;
}

export function ComputerPanel({ device, status, failed, onRun }: ComputerPanelProps) {
  const [sure, setSure] = useState("");
  const [level, setLevel] = useState<number | null>(null);
  const sent = useRef(0);
  const sliding = useRef(false);
  const Icon = device.kind === "mac" ? Laptop : Monitor;
  const power = battery(status);
  const isAwake = status?.ok !== false && status?.power === "on";

  useEffect(() => { if (!sure) return; const t = window.setTimeout(() => setSure(""), SURE_MS); return () => window.clearTimeout(t); }, [sure]);
  useEffect(() => {
    if (sliding.current) return;
    setLevel(status?.volume != null && !isNaN(Number(status.volume)) ? Number(status.volume) : null);
  }, [status?.volume]);

  const act = (action: string) => {
    if (ASK_TWICE.includes(action) && sure !== action) return setSure(action);
    setSure("");
    onRun("set_power", { action });
  };
  const slide = (to: number, done = false) => {
    setLevel(to);
    const now = Date.now();
    if (done || now - sent.current >= SLIDE_MS) {
      sent.current = now;
      onRun("set_volume", { action: "set", amount: to });
    }
  };

  return (
    <div className="grid w-full grid-cols-1 gap-x-8 gap-y-7 @[50rem]:grid-cols-2 @[50rem]:items-start">
      <section className="flex flex-col gap-5 rounded-[1.75rem] border border-edge bg-panel p-5 shadow-lift @[50rem]:row-span-2">
        <div className="flex items-center gap-4">
          <span className={cn("grid size-14 shrink-0 place-items-center rounded-2xl", isAwake ? "bg-sunday text-ground" : "bg-well text-soft")}>
            <Icon className="size-6" strokeWidth={1.6} />
          </span>
          <div className="min-w-0">
            <p className="text-row font-medium">{status ? (status.ok === false ? "Not answering" : isAwake ? (status.locked ? "Locked" : "Awake") : "Asleep") : "Asking"}</p>
            <p className="line-clamp-2 text-label text-soft">{status?.say || "Asking it how it is"}</p>
          </div>
        </div>

        {power && (
          <div className="flex items-center gap-3">
            {power.charging ? <BatteryCharging className="size-4 text-soft" strokeWidth={1.75} /> : <Battery className="size-4 text-soft" strokeWidth={1.75} />}
            <span className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-well">
              {/* Under a fifth and not charging, the battery needs plugging in: yellow. */}
              <span className={cn("absolute inset-y-0 left-0 rounded-full transition-[width] duration-500", power.level <= 20 && !power.charging ? "bg-needs" : "bg-ink")}
                style={{ width: `${power.level}%` }} />
            </span>
            <span className="w-10 text-right text-row font-medium tabular-nums">{power.level}%</span>
          </div>
        )}

        {facts(status).length > 0 && (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 border-t border-edge pt-4">
            {facts(status).map(([k, v]) => (
              <div key={k} className="min-w-0">
                <dt className="text-label text-soft">{k}</dt>
                <dd className="truncate text-row font-medium">{v}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>

      <Section title="Power" aside={sure && <span className="text-label text-trouble-ink">Press again to {sure === "restart" ? "restart" : "shut down"}</span>}>
        <div className="grid grid-cols-3 gap-2">
          {ACTIONS.map(([action, label, ActionIcon]) => (
            <RemoteKey key={action} shape="tile" label={sure === action ? `Press Again to ${label}` : label} onPress={() => act(action)}
              failed={failed?.tool === "set_power" && failed.key === action && Date.now() - failed.at < 1000}
              className={cn("h-[4.5rem] flex-col gap-1.5 text-label font-medium", sure === action && "bg-trouble text-ground hover:bg-trouble active:bg-trouble")}>
              <ActionIcon strokeWidth={1.75} />{sure === action ? "Press Again" : label}
            </RemoteKey>
          ))}
        </div>
      </Section>

      <Section title="Volume" aside={level != null && <span className="text-row font-medium tabular-nums">{status?.muted ? "Muted" : level}</span>}>
        <div className="flex items-center gap-2 rounded-full bg-well p-1.5 [--key:2.5rem]">
          <RemoteKey label={status?.muted ? "Unmute" : "Mute"} lit={!!status?.muted} className="bg-ground hover:bg-ground"
            onPress={() => onRun("set_volume", { action: status?.muted ? "unmute" : "mute" })}>
            {status?.muted ? <VolumeX strokeWidth={1.75} /> : <Volume2 strokeWidth={1.75} />}
          </RemoteKey>
          {level != null ? (
            <input type="range" min={0} max={100} value={level} aria-label="Volume"
              onPointerDown={() => { sliding.current = true; }} onPointerUp={(e) => { sliding.current = false; slide(Number(e.currentTarget.value), true); }}
              onChange={(e) => slide(Number(e.target.value))}
              className="no-drag h-1.5 min-w-0 flex-1 cursor-pointer accent-sunday" />
          ) : <span className="flex-1 text-center text-label text-soft">Level unknown</span>}
          <RemoteKey label="Volume Down" repeats className="bg-transparent" onPress={() => onRun("set_volume", { action: "down", amount: 6 })}><Minus strokeWidth={2} /></RemoteKey>
          <RemoteKey label="Volume Up" repeats className="bg-transparent" onPress={() => onRun("set_volume", { action: "up", amount: 6 })}><Plus strokeWidth={2} /></RemoteKey>
        </div>
      </Section>

      <Section title="Open">
        <Words placeholder="An app or a web address" label="Open It" button="Open" onSend={(target) => onRun("open", { target })} />
      </Section>
      <Section title="Message">
        <Words placeholder="Put a message on its screen" label="Show It" button="Show" onSend={(message) => onRun("show_message", { message })} />
      </Section>
    </div>
  );
}
