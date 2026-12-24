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
export function PowerDot({ status }: { status?: DeviceStatus }) {
  const isOn = status?.ok !== false && status?.power === "on";
  const isKnown = !!status && status.ok !== false && status.online !== null;
  return <span aria-hidden className={cn("size-2 shrink-0 rounded-full border transition-colors duration-300", isOn ? "border-sunday bg-sunday" : isKnown ? "border-soft" : "border-edge bg-edge")} />;
}

// How it is, in a word or two.
export function line(s?: DeviceStatus) {
  if (!s) return "Asking";
  if (s.ok === false) return "Not answering";
  if (s.power === "off") return "Off";
  if (s.power && s.power !== "on") return "Asleep";
  if (s.signed_in === false) return "At the sign-in screen";
  if (s.locked) return "Locked";
  const said = s.app || s.front_app || "On";
  return said[0].toUpperCase() + said.slice(1);
}

export const iconOf = (d: Device) => (d.type === "tv" ? Tv : d.kind === "mac" ? Laptop : Monitor);

// The devices in a column, grouped, for a window with room for one.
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
                const Icon = iconOf(d), s = statuses[d.device], isPicked = d.device === picked;
                return (
                  <li key={d.device}>
                    <button type="button" onClick={() => onPick(d.device)} aria-current={isPicked}
                      className={cn("no-drag flex w-full items-center gap-3 rounded-row px-2.5 py-2 text-left transition-colors duration-150 active:bg-edge", isPicked ? "bg-well" : "hover:bg-well/60")}>
                      <span className={cn("grid size-8 shrink-0 place-items-center rounded-lg transition-colors", isPicked ? "bg-sunday text-ground" : "bg-well text-soft")}>
                        <Icon className="size-4" strokeWidth={1.75} />
                      </span>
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

// Brings a chip into view by scrolling its own row only, never the window.
function show(chip: HTMLElement) {
  const row = chip.parentElement!;
  const left = chip.offsetLeft - row.offsetLeft, right = left + chip.offsetWidth;
  if (left < row.scrollLeft) row.scrollTo({ left: left - 12, behavior: "smooth" });
  else if (right > row.scrollLeft + row.clientWidth) row.scrollTo({ left: right - row.clientWidth + 12, behavior: "smooth" });
}

// The devices in a row of chips, for a narrow window: the picked one filled in.
export function DeviceChips({ devices, statuses, picked, onPick }: DeviceListProps) {
  return (
    <nav aria-label="Devices" className="no-drag flex snap-x gap-2 overflow-x-auto px-3 pb-3 [scrollbar-width:none]">
      {devices.map((d) => {
        const Icon = iconOf(d), isPicked = d.device === picked;
        return (
          <button key={d.device} type="button" onClick={() => onPick(d.device)} aria-current={isPicked}
            ref={(el) => { if (isPicked && el) show(el); }}
            className={cn("flex h-10 shrink-0 snap-start items-center gap-2 rounded-full border pr-3.5 pl-3 text-row font-medium transition-colors duration-150 active:scale-[.97]",
              isPicked ? "border-sunday bg-sunday text-ground" : "border-edge hover:bg-well")}>
            <Icon className="size-4" strokeWidth={1.75} />
            <span className="max-w-40 truncate">{d.name}</span>
            {!isPicked && <PowerDot status={statuses[d.device]} />}
          </button>
        );
      })}
    </nav>
  );
}
