// The Devices window's state: the devices, how each is, the one picked, and the last thing Sunday said.
// What was last known opens with the window, so it shows at once and is brought up to date as each
// device answers. A press shows on the remote the moment it is made; presses made while one is on its
// way go together in the next call, in order, so nothing waits on the one before.

import { useCallback, useEffect, useRef, useState } from "react";
import type { Device, DeviceAnswer, DeviceApp, DeviceStatus, DeviceTool } from "@/models/devices/Device";

const PICKED = "devices.picked";
const KNOWN = "devices.known";   // the devices and how each was, as last seen
const REFRESH_MS = 10000;        // how often the picked device is asked again while the window is in front
const SETTLE_MS = 1200;          // a device is asked again this long after the last thing done to it
const QUIET: DeviceTool[] = ["device_status", "list_apps", "press_keys"];

type Statuses = Record<string, DeviceStatus | undefined>;
export type Said = { text: string; ok: boolean; at: number };
export type Failed = { key: string; tool: DeviceTool; at: number };

function known(): { devices: Device[]; statuses: Statuses } {
  try { return JSON.parse(localStorage.getItem(KNOWN) || "") } catch { return { devices: [], statuses: {} }; }
}

// What a call is expected to change, shown before the device says so.
function expect(tool: DeviceTool, args: Record<string, unknown>, s?: DeviceStatus): Partial<DeviceStatus> | null {
  if (tool === "set_power") {
    const a = String(args.action);
    if (a === "on" || a === "wake") return { power: "on", ok: true };
    if (a === "off" || a === "sleep" || a === "shutdown") return { power: "standby" };
    if (a === "lock") return { locked: true };
  }
  if (tool === "set_volume") {
    const a = String(args.action), now = Number(s?.volume);
    if (a === "mute") return { muted: true };
    if (a === "unmute") return { muted: false };
    if (a === "set") return { volume: Number(args.amount), muted: false };
    if (!isNaN(now) && (a === "up" || a === "down")) return { volume: Math.max(0, Math.min(100, now + (a === "up" ? 1 : -1) * Number(args.amount || 1))) };
  }
  return null;
}

export function useDevices() {
  const first = useRef(known()).current;
  const [devices, setDevices] = useState<Device[]>(first.devices);
  const [statuses, setStatuses] = useState<Statuses>(first.statuses);
  const [apps, setApps] = useState<Record<string, DeviceApp[] | string | undefined>>({});
  const [picked, setPicked] = useState(() => localStorage.getItem(PICKED) || first.devices[0]?.device || "");
  const [said, setSaid] = useState<Said | null>(null);
  const [failed, setFailed] = useState<Failed | null>(null);
  const [isOffline, setIsOffline] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [sending, setSending] = useState(0);
  const settle = useRef<Record<string, number>>({});
  const queue = useRef<Record<string, { keys: string[]; flying: boolean }>>({});
  const volume = useRef<Record<string, { turn: Promise<unknown>; set: number }>>({});

  useEffect(() => {
    if (devices.length) localStorage.setItem(KNOWN, JSON.stringify({ devices, statuses }));
  }, [devices, statuses]);

  const patch = useCallback((id: string, change: Partial<DeviceStatus>) => {
    setStatuses((all) => ({ ...all, [id]: { ok: true, ...all[id], ...change } }));
  }, []);

  const ask = useCallback(async (id: string) => {
    const s = await window.devices.call<DeviceStatus>("device_status", { device: id });
    if (!s.unreachable) setStatuses((all) => ({ ...all, [id]: s }));
  }, []);

  const askSoon = useCallback((id: string) => {
    window.clearTimeout(settle.current[id]);
    settle.current[id] = window.setTimeout(() => ask(id), SETTLE_MS);
  }, [ask]);

  const load = useCallback(async () => {
    setIsLoading(true);
    try {
      const list = await window.devices.list();
      setIsOffline(!!list.unreachable);
      if (!list.devices) return;
      setDevices(list.devices);
      setPicked((p) => (list.devices!.some((d) => d.device === p) ? p : list.devices![0]?.device || ""));
      await Promise.all(list.devices.map((d) => ask(d.device)));
    } finally { setIsLoading(false); }
  }, [ask]);

  const pick = useCallback((id: string) => {
    setPicked(id);
    localStorage.setItem(PICKED, id);
    ask(id);
  }, [ask]);

  const tell = useCallback((out: DeviceAnswer, quiet: boolean) => {
    if (!quiet || !out.ok) setSaid({ text: out.say || (out.ok ? "Done." : "That didn't work."), ok: out.ok, at: Date.now() });
    if (out.unreachable) setIsOffline(true);
  }, []);

  // Sends what has gathered for a device, and again for whatever gathered while that was on its way.
  const flush = useCallback(async (id: string) => {
    const q = queue.current[id];
    if (!q || q.flying || !q.keys.length) return;
    const keys = q.keys.splice(0);
    q.flying = true;
    setSending((n) => n + 1);
    try {
      const out = await window.devices.call("press_keys", { device: id, keys });
      tell(out, true);
      if (!out.ok) setFailed({ key: keys[keys.length - 1], tool: "press_keys", at: Date.now() });
    } finally {
      q.flying = false;
      setSending((n) => n - 1);
      askSoon(id);
      flush(id);
    }
  }, [tell, askSoon]);

  const press = useCallback((key: string) => {
    const id = picked;
    if (!id) return;
    (queue.current[id] ||= { keys: [], flying: false }).keys.push(key);
    flush(id);
  }, [picked, flush]);

  // One volume call at a time per device, in order. A level replaced by a newer one while it waited is not sent.
  const inTurn = useCallback((id: string, args: Record<string, unknown>): Promise<DeviceAnswer | null> => {
    const v = (volume.current[id] ||= { turn: Promise.resolve(), set: 0 });
    const mine = args.action === "set" ? ++v.set : 0;
    const out = v.turn.then(() => (mine && mine !== v.set ? null : window.devices.call("set_volume", { device: id, ...args })));
    v.turn = out.catch(() => {});
    return out;
  }, []);

  // One call on the picked device. What it should change shows at once; its answer is said, and the
  // device is asked again once it settles.
  const run = useCallback(async (tool: DeviceTool, args: Record<string, unknown> = {}) => {
    const id = picked;
    if (!id) return null;
    const before = statuses[id];
    const change = expect(tool, args, before);
    if (change) patch(id, change);
    setSending((n) => n + 1);
    try {
      const out = tool === "set_volume" ? await inTurn(id, args) : await window.devices.call(tool, { device: id, ...args });
      if (!out) return null;
      tell(out, QUIET.includes(tool));
      if (!out.ok) {
        setFailed({ key: String(args.action ?? tool), tool, at: Date.now() });
        if (change && before) setStatuses((all) => ({ ...all, [id]: before }));
      }
      return out as DeviceAnswer;
    } finally {
      setSending((n) => n - 1);
      if (!QUIET.includes(tool)) askSoon(id);
    }
  }, [picked, statuses, patch, tell, askSoon, inTurn]);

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
  return {
    devices, statuses, apps, device, status: device && statuses[device.device], picked, pick, press, run, loadApps,
    said, failed, isSending: sending > 0, isLoading, isOffline, reload: load,
  };
}
