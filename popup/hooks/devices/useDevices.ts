// The Devices window's state: the devices, how each is, the one picked, and the last thing Sunday said.
// The list comes at once; each device's state comes as it answers, since a TV asleep or a computer over
// SSH can take seconds.

import { useCallback, useEffect, useRef, useState } from "react";
import type { Device, DeviceAnswer, DeviceApp, DeviceStatus, DeviceTool } from "@/models/devices/Device";

const PICKED = "devices.picked";
const REFRESH_MS = 15000;        // how often the picked device is asked again while the window is in front
const SETTLE_MS = 1500;          // a device's state is asked again this long after a call changes it
const QUIET: DeviceTool[] = ["device_status", "list_apps"];

export function useDevices() {
  const [devices, setDevices] = useState<Device[]>([]);
  const [statuses, setStatuses] = useState<Record<string, DeviceStatus | undefined>>({});
  const [apps, setApps] = useState<Record<string, DeviceApp[] | string | undefined>>({});
  const [picked, setPicked] = useState(() => localStorage.getItem(PICKED) || "");
  const [said, setSaid] = useState<{ text: string; ok: boolean; at: number } | null>(null);
  const [isOffline, setIsOffline] = useState(false);
  const [busy, setBusy] = useState("");
  const settle = useRef<number>(0);

  const ask = useCallback(async (id: string) => {
    const s = await window.devices.call<DeviceStatus>("device_status", { device: id });
    setStatuses((all) => ({ ...all, [id]: s }));
  }, []);

  const load = useCallback(async () => {
    const list = await window.devices.list();
    setIsOffline(!!list.unreachable);
    if (!list.devices) return;
    setDevices(list.devices);
    setPicked((p) => (list.devices!.some((d) => d.device === p) ? p : list.devices![0]?.device || ""));
    await Promise.all(list.devices.map((d) => ask(d.device)));
  }, [ask]);

  const pick = useCallback((id: string) => {
    setPicked(id);
    localStorage.setItem(PICKED, id);
    ask(id);
  }, [ask]);

  // One call on the picked device. Its answer is said, and the device is asked again once it settles.
  const run = useCallback(async (tool: DeviceTool, args: Record<string, unknown> = {}, label: string = tool) => {
    const id = picked;
    if (!id) return null;
    setBusy(label);
    try {
      const out = await window.devices.call(tool, { device: id, ...args });
      if (!QUIET.includes(tool) || !out.ok) setSaid({ text: out.say || (out.ok ? "Done." : "That didn't work."), ok: out.ok, at: Date.now() });
      if (!QUIET.includes(tool)) {
        window.clearTimeout(settle.current);
        settle.current = window.setTimeout(() => ask(id), SETTLE_MS);
      }
      return out as DeviceAnswer;
    } finally { setBusy(""); }
  }, [picked, ask]);

  const loadApps = useCallback(async (id: string) => {
    const out = await window.devices.call<DeviceAnswer & { apps?: DeviceApp[] }>("list_apps", { device: id });
    setApps((all) => ({ ...all, [id]: out.apps || out.say || "No apps listed." }));
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const again = window.setInterval(() => { if (document.hasFocus() && picked) ask(picked); }, REFRESH_MS);
    const back = () => load();
    window.addEventListener("focus", back);
    return () => { window.clearInterval(again); window.removeEventListener("focus", back); };
  }, [picked, ask, load]);

  const device = devices.find((d) => d.device === picked);
  return { devices, statuses, apps, device, status: device && statuses[device.device], picked, pick, run, loadApps, said, busy, isOffline, reload: load };
}
