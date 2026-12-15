// Sunday's Devices window: every TV and computer in the house on the left, and the one picked on the
// right as a remote for its kind. The devices and what they can do are the Core's.

import { RefreshCw } from "lucide-react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Button } from "@/components/controls/Button";
import { useDevices } from "@/hooks/devices/useDevices";
import "@/styles/ChatTheme.css";
import { cn } from "@/utils/classes/ClassNameUtility";
import { fade, spring } from "@/utils/motions/MotionUtility";
import { ComputerPanel } from "./parts/ComputerPanel";
import { DeviceList } from "./parts/DeviceList";
import { TVRemote } from "./parts/TVRemote";

const isMac = window.devices.platform === "darwin";
const SAID_MS = 5000;            // how long what Sunday said stays under the remote

function DeviceView() {
  const d = useDevices();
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
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [d.reload]);

  return (
    <div className="flex h-full flex-col">
      <header className={cn("drag flex h-13 shrink-0 items-center gap-2 px-3", isMac && "pl-22")}>
        <h1 className="flex-1 text-row font-medium">Devices</h1>
        <Button size="icon" aria-label="Ask Every Device Again" title="Ask Every Device Again" onClick={() => d.reload()}><RefreshCw className="size-4" strokeWidth={1.75} /></Button>
      </header>

      <div className="flex min-h-0 flex-1 gap-2 px-2 pb-2">
        <aside className="no-drag flex w-64 shrink-0 flex-col overflow-hidden rounded-card border border-edge bg-panel">
          {d.isOffline
            ? <p className="p-4 text-row text-soft">The Core is out of reach, so the devices can't be listed.</p>
            : <DeviceList devices={d.devices} statuses={d.statuses} picked={d.picked} onPick={d.pick} />}
        </aside>

        <main className="relative min-w-0 flex-1 overflow-y-auto px-6 pt-4">
          <AnimatePresence mode="wait" initial={false}>
            {d.device && (
              <motion.div key={d.device.device} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={fade}>
                {d.device.type === "tv"
                  ? <TVRemote device={d.device} status={d.status} apps={d.apps[d.device.device]} busy={d.busy} onRun={d.run} onApps={() => d.loadApps(d.device!.device)} />
                  : <ComputerPanel device={d.device} status={d.status} busy={d.busy} onRun={d.run} />}
              </motion.div>
            )}
          </AnimatePresence>
        </main>
      </div>

      <AnimatePresence>
        {isSaying && d.said && (
          <motion.p key={d.said.at} role="status" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={spring}
            className={cn("pointer-events-none fixed bottom-5 left-1/2 max-w-[min(560px,80vw)] -translate-x-1/2 rounded-full border border-edge bg-raised px-4 py-2 text-center text-row shadow-lift backdrop-blur-2xl",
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
