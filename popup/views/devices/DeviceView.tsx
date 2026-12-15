// Sunday's Devices window: every TV and computer in the house, and the one picked as a remote for its
// kind. With room, the devices are a column on the left; in a narrow window they are a row of chips
// over the remote. The devices and what they can do are the Core's.

import { RefreshCw } from "lucide-react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Button } from "@/components/controls/Button";
import { useDevices } from "@/hooks/devices/useDevices";
import "@/styles/ChatTheme.css";
import "@/styles/DeviceTheme.css";
import { cn } from "@/utils/classes/ClassNameUtility";
import { fade, spring } from "@/utils/motions/MotionUtility";
import { ComputerPanel } from "./parts/ComputerPanel";
import { DeviceChips, DeviceList, line } from "./parts/DeviceList";
import { TVRemote } from "./parts/TVRemote";

const isMac = window.devices.platform === "darwin";
const SAID_MS = 5000;            // how long what Sunday said stays under the remote
const WIDE = "(min-width: 760px)";

function useWide() {
  const [isWide, setIsWide] = useState(() => matchMedia(WIDE).matches);
  useEffect(() => {
    const m = matchMedia(WIDE), on = () => setIsWide(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return isWide;
}

function DeviceView() {
  const d = useDevices();
  const isWide = useWide();
  const [isSaying, setIsSaying] = useState(false);

  useEffect(() => {
    if (!d.said) return;
    setIsSaying(true);
    const t = window.setTimeout(() => setIsSaying(false), SAID_MS);
    return () => window.clearTimeout(t);
  }, [d.said]);
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "w" && !isMac) { e.preventDefault(); window.devices.close(); }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "r") { e.preventDefault(); d.reload(); }
      // Cmd or Ctrl with a number picks that device, in the order they're listed.
      const n = Number(e.key);
      if ((e.metaKey || e.ctrlKey) && n >= 1 && n <= d.devices.length) { e.preventDefault(); d.pick(d.devices[n - 1].device); }
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [d.reload, d.pick, d.devices]);

  const list = { devices: d.devices, statuses: d.statuses, picked: d.picked, onPick: d.pick };
  const empty = d.isOffline ? "The Core is out of reach, so the devices can't be listed." : d.devices.length ? "" : "Asking the Core for the devices.";

  return (
    <div className="flex h-full flex-col">
      <header className={cn("drag flex h-13 shrink-0 items-center gap-2 px-3", isMac && "pl-22")}>
        <h1 className="flex-1 truncate text-row font-medium">{isWide || !d.device ? "Devices" : d.device.name}</h1>
        {/* Blue while something is on its way to a device: Sunday at work. */}
        <span aria-hidden className={cn("size-1.5 rounded-full bg-sunday transition-opacity duration-300", d.isSending ? "opacity-100" : "opacity-0")} />
        <Button size="icon" aria-label="Ask Every Device Again" title="Ask Every Device Again" onClick={() => d.reload()}>
          <RefreshCw className={cn("size-4", d.isLoading && "animate-spin [animation-duration:1.2s]")} strokeWidth={1.75} />
        </Button>
      </header>

      {!isWide && d.devices.length > 0 && <DeviceChips {...list} />}

      <div className="flex min-h-0 flex-1 gap-2 px-2 pb-2">
        {isWide && (
          <aside className="no-drag flex w-60 shrink-0 flex-col overflow-hidden rounded-card border border-edge bg-panel">
            {empty ? <p className="p-4 text-row text-soft">{empty}</p> : <DeviceList {...list} />}
          </aside>
        )}

        <main className="@container relative min-w-0 flex-1 overflow-y-auto px-[clamp(8px,3vw,32px)] pt-2 pb-16">
          {!isWide && empty && <p className="p-4 text-center text-row text-soft">{empty}</p>}
          <AnimatePresence mode="wait" initial={false}>
            {d.device && (
              <motion.div key={d.device.device} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={fade}
                className="mx-auto flex w-full max-w-5xl flex-col gap-5">
                {isWide && (
                  <div className="min-w-0">
                    <h2 className="truncate text-[22px] leading-tight font-medium tracking-tight">{d.device.name}</h2>
                    <p className="truncate text-row text-soft">{[d.device.room, line(d.status)].filter(Boolean).join(" · ")}</p>
                  </div>
                )}
                {d.device.type === "tv"
                  ? <TVRemote device={d.device} status={d.status} apps={d.apps[d.device.device]} failed={d.failed} onPress={d.press} onRun={d.run} onApps={() => d.loadApps(d.device!.device)} />
                  : <ComputerPanel device={d.device} status={d.status} failed={d.failed} onRun={d.run} />}
              </motion.div>
            )}
          </AnimatePresence>
        </main>
      </div>

      <AnimatePresence>
        {isSaying && d.said && (
          <motion.p key={d.said.at} role="status" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={spring}
            className={cn("pointer-events-none fixed bottom-4 left-1/2 max-w-[min(560px,calc(100vw-32px))] -translate-x-1/2 rounded-full border border-edge bg-raised px-4 py-2 text-center text-row shadow-lift backdrop-blur-2xl",
              !d.said.ok && "text-trouble-ink")}>
            {d.said.text}
          </motion.p>
        )}
      </AnimatePresence>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <MotionConfig reducedMotion="user" transition={spring}>
    <DeviceView />
  </MotionConfig>,
);
