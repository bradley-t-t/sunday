import { Laptop, Monitor, Tv } from "lucide-react";
import type { Device, DeviceStatus } from "@/models/devices/Device";
import { cn } from "@/utils/classes/ClassNameUtility";

interface DeviceListProps {
  devices: Device[];
  statuses: Record<string, DeviceStatus | undefined>;
  picked: string;
  onPick: (id: string) => void;
}

const GROUPS = [["tv", "TVs"], ["computer", "Computers"]] as const;

// Filled when it's on, hollow when it's off or asleep, faint while it hasn't answered.
function PowerDot({ status }: { status?: DeviceStatus }) {
  const isOn = status?.ok !== false && status?.power === "on";
  const isKnown = !!status && status.ok !== false && status.online !== null;
  return <span aria-hidden className={cn("size-2 shrink-0 rounded-full border", isOn ? "border-ink bg-ink" : isKnown ? "border-soft" : "border-edge bg-edge")} />;
}

// How it is, in a word or two.
function line(s?: DeviceStatus) {
  if (!s) return "Asking";
  if (s.ok === false) return "Not answering";
  if (s.power === "off") return "Off";
  if (s.power && s.power !== "on") return "Asleep";
  if (s.signed_in === false) return "At the sign-in screen";
  if (s.locked) return "Locked";
  const said = s.app || s.front_app || "On";
  return said[0].toUpperCase() + said.slice(1);
}

const icon = (d: Device) => (d.type === "tv" ? Tv : d.kind === "mac" ? Laptop : Monitor);

export function DeviceList({ devices, statuses, picked, onPick }: DeviceListProps) {
  return (
    <nav aria-label="Devices" className="flex flex-col gap-4 overflow-y-auto p-2">
      {GROUPS.map(([type, title]) => {
        const group = devices.filter((d) => d.type === type);
        if (!group.length) return null;
        return (
          <section key={type}>
            <h2 className="px-2.5 pb-1 text-label font-medium text-soft">{title}</h2>
            <ul className="flex flex-col gap-0.5">
              {group.map((d) => {
                const Icon = icon(d), s = statuses[d.device];
                return (
                  <li key={d.device}>
                    <button type="button" onClick={() => onPick(d.device)} aria-current={d.device === picked}
                      className={cn("flex w-full items-center gap-3 rounded-row px-2.5 py-2 text-left transition-colors duration-150", d.device === picked ? "bg-well" : "hover:bg-well/60")}>
                      <Icon className="size-4 shrink-0 text-soft" strokeWidth={1.75} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-row font-medium">{d.name}</span>
                        <span className="block truncate text-label text-soft">{line(s)}</span>
                      </span>
                      <PowerDot status={s} />
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </nav>
  );
}
