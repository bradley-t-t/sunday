// A device in the house as the Core lists it (devices/services/devices/DeviceService.py), and what its
// calls answer.

export type DeviceType = "tv" | "computer";
export type DeviceKind = "roku" | "webos" | "mac" | "windows";

export interface Device {
  device: string;               // its id
  name: string;
  type: DeviceType;
  kind: DeviceKind;
  room: string | null;
  model?: string;
}

// Every answer has `say`, the sentence for the owner. `ok` is false when the call failed.
export interface DeviceAnswer {
  ok: boolean;
  say?: string;
  unreachable?: boolean;        // the Core itself was out of reach
}

export interface DeviceStatus extends DeviceAnswer {
  online?: boolean | null;
  power?: string;               // on, off or standby
  app?: string | null;          // a TV's app or input
  volume?: string | number;
  muted?: boolean;
  battery?: string;
  locked?: boolean;
  signed_in?: boolean;
  front_app?: string;
  uptime?: string;
  uptime_hours?: number;
}

export interface DeviceApp {
  id: string;
  name: string;
  type: string;                 // an app, or an input (tvin, input)
}

export type DeviceTool = "device_status" | "set_power" | "set_volume" | "press_keys" | "open" | "type_text" | "show_message" | "list_apps";

// What services/bridges/DeviceBridgeService.js gives the page as window.devices.
export interface DeviceBridge {
  platform: string;
  list(): Promise<DeviceAnswer & { devices?: Device[] }>;
  call<T extends DeviceAnswer | null = DeviceAnswer>(tool: DeviceTool, args: Record<string, unknown>): Promise<T>;
  close(): void;
}

declare global {
  interface Window { devices: DeviceBridge }
}
