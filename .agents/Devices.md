# The devices

`devices/` is the house's device manager: every TV, computer and thermostat by name, one call shape for every
kind, served as MCP tools and as a command line. It runs on the Pi in `~/sunday-devices`, which is on
the house LAN.

- `~/.config/owner/devices.json` on the Pi, `{"devices": [...]}`: the devices, never in the repo
  (`SUNDAY_DEVICES_REGISTRY` names another file). Each has an `id`, a `name`, a `kind`
  (its driver), a `room`, `aliases` (what people call it), its hardware addresses in `mac` and either
  its last known `ip`, the `ssh` host the Pi reaches it by or, for a thermostat, its id in `sensi`. A new device is a new entry, and a new
  kind is a new driver in `DRIVERS` (`DeviceService.py`).
- `devices/services/devices/DeviceService.py`: finds a device from how a person names it (id, name,
  alias, then room), and runs one command on it. Its command line prints one JSON line whose `say`
  is the sentence to tell the owner.
- `devices/DeviceMCPServer.py`: the same commands as MCP tools, with no MCP library. Over stdio by
  default; with `--http 8796` over HTTP at `/mcp`, answering only loopback and tailnet addresses
  (`deploy/sunday-devices.service`).
- `devices/services/discoveries/DiscoveryService.py`: the router moves devices, so a device that
  doesn't answer at its last address is found again by its hardware address (the neighbour table,
  then an SSDP sweep). The address that answered is kept in `state/addresses.json`. `strangers()`
  finds the Roku and LG TVs answering SSDP on the LAN, and the Macs and Windows PCs seen on the
  tailnet in the last 7 days, that no entry names by hardware address or `ssh` host.
- `ops/sunday-device-check.py` runs `DeviceService.py unknown` every 3 minutes. Each device it lists
  is a problem of its own, and one that stays 15 minutes puts the run in attention, which files a
  ticket asking for its registry entry.

## The drivers

| Kind | Driver | How |
| --- | --- | --- |
| `roku` | `services/televisions/RokuService.py` | Roku's External Control Protocol, HTTP on port 8060. A command goes straight to the last known address once it connects; the TV is only looked for when it doesn't. A TV in deep standby is woken by Wake-on-LAN. A TV set to Limited for mobile apps takes buttons and launches but won't list its apps, so common apps are opened by their channel ids. |
| `webos` | `services/televisions/WebOSService.py` | LG's local websocket API through `aiowebostv`. The first call shows an Allow prompt on the TV and the key it gives is kept in `state/webos-<id>.json`. Turning on is Wake-on-LAN, which needs Turn on via Wi-Fi on the TV. |
| `mac` | `services/computers/MacService.py` | SSH as the signed-in user: `pmset`, `osascript`, `open`. A sleeping Mac answers nothing. |
| `windows` | `services/computers/WindowsService.py` | SSH and PowerShell. What the person at the screen should see or hear runs through the scheduled task `SundayDevice` in the signed-in desktop, so it needs someone signed in. Waking is Wake-on-LAN. |
| `sensi` | `services/thermostats/SensiService.py` | Sensi's cloud, over socket.io as its own app does. Each command connects, reads the state the thermostat pushes, and calls a change done only when the thermostat shows it. `hold` sets auto between two set points and turns the thermostat's own schedule off. On auto a temperature goes to the heating or cooling set point that brings the room to it, and the other moves only to keep the deadband. Temperatures outside 55 to 85 are refused. |

Sensi's sign-in is `~/.config/owner/sensi.json` on the Pi, mode 600, never in the repo: `client_id`,
`client_secret` and `refresh_token`, with the `access_token` it last gave. Every renewal replaces the
refresh token, so nothing else may use it. `signins` renews it when it is due, the device check runs
that every 3 minutes, and a refused sign-in puts the check in attention. A new one is the
`refresh_token` in the answer to `token?device=` when signing in at manager.sensicomfort.com.

## Who is home

`devices/services/presences/PresenceService.py` sets the thermostats by where the household's phones are. The device
check runs its `tick` every 3 minutes.

- **The reading.** `FindMy` on the Mac mini lists the owner's iPhone under Devices and the phones shared with
  the owner under People. `FindMyReaderService.swift`, sent over SSH and compiled there once per version into
  `~/Library/Caches/sunday/`, opens `FindMy`, pictures its window, reads the picture and closes it. The Mac
  mini stays locked: a locked Mac draws its windows but gives nothing else their contents. A Mac mini someone is
  using is left alone: a key, a click or a scroll in the last 5 minutes, never pointer movement, which its mouse
  reports with nobody there. `FindMy` left open says "Paused", so it is opened for each reading.
- **The distance.** A row gives a town and an age. Miles from home come from the pin, on a map whose scale and
  offset are fitted to the towns named on it; Apple's geocoder places each town once (`state/towns.json`).
  Both maps are pictured close and zoomed out. The close People map can show only a few streets, so a shared
  phone is measured on whichever of the two more towns agree on.
- **The house** (`HouseStateService.py`) is `here` when anyone is home, `coming` while someone is on a trip home, and
  `gone` after 10 minutes with everyone away. A distance keeps its own error, a fraction of a mile from a pin and
  5 miles from a town's center, and only what is left after both errors counts as nearer or farther. A trip starts
  when two readings are each nearer than the one before, a mile or more in all, within half an hour, and none
  between went back. It holds until the phone is home, is a mile farther again, or has come no nearer for 25
  minutes. A trip of about 2 miles is over before two readings 3 minutes apart can show it.
- **A phone that can't be placed.** One placed more than 25 minutes ago can't be told: the state holds, and after an
  hour of that it is `here` and the check raises it. A row with a town and no measurable pin is placed by the town's
  own center: well outside home it is away like any other. A phone in a nearer town, or one the geocoder doesn't
  know, may be on its way: the house never turns `gone` while one is. An empty house turns `coming` at the second
  such reading, for an hour, then `here`, and the check raises it. The owner's phone answering on the house Wi-Fi
  counts as home when `FindMy` can't place it.
- **The setting** happens only when the state changes, and is tried again every tick until the thermostat shows
  it. A temperature set by hand stands until the next change, or until the thermostat's time in `daily`, when it
  is set again once if the house is `here` or `coming`.
- **Settings** are in `~/.config/owner/presence.json` on the Pi, mode 600, never in the repo: `state` (for town
  names), `people` (`id`, `name`, `list` devices or people, `row` as `FindMy` names it, `mac` for the Wi-Fi) and
  `thermostats`, each with `[heat to, cool to]` for `here`, `coming` and `gone`, and `daily`, a time like
  `"18:00"` for each thermostat that is set again every day. Without the file nothing is set.
- **What is kept**: `state/presence.json` has each phone's distances for the last half hour, no positions,
  and `set_at`, when each thermostat was last set. `state/readings.jsonl` has one line a reading, the newest 4,000
  to 4,400: when, each phone's place, miles, error and age, and the house it made.

`PresenceService.py where` reads now and says who is home, setting nothing; `tick --dry` says what a tick would do;
`PresenceService.py replay` runs the kept readings through the code as it is now and counts the trips with no arrival.

## Commands

    DeviceService.py list
    DeviceService.py status <device>
    DeviceService.py power <device> on|off|wake|sleep|lock|screen_off|screen_on|restart|shutdown
    DeviceService.py volume <device> up|down|mute|unmute|set [amount]
    DeviceService.py keys <device> <key> [key ...]
    DeviceService.py open <device> <app, input or URL>
    DeviceService.py type <device> <text>
    DeviceService.py notify <device> <message>
    DeviceService.py apps <device>
    DeviceService.py thermostat <device> [degrees] [heat|cool|auto|off] [fan_auto|fan_on]
    DeviceService.py pair <device>
    DeviceService.py unknown
    DeviceService.py signins

Run them with `~/sunday-devices/venv/bin/python ~/sunday-devices/services/devices/DeviceService.py`.

## Who uses it

- The voice session gets the tools through `--mcp-config` (`device_tools()` in
  `server/services/claude_sessions/VoiceSessionService.py`).
- Every chat reply, the local model's and Claude's, gets the same `devices` entry through `--mcp-config`
  (`popup/services/chats/ChatDeviceService.js`), picked by the computer answering.
- The Devices window on the Mac and Windows (`popup/views/devices/`) and the Devices sheet on the iPhone
  (`clients/ios/app/views/devices/`) are a remote for a TV's kind and a panel for a computer, over the car
  gateway's `/car/devices` (Phone.md). They open on what was last known (localStorage, UserDefaults);
  `list_devices` with `status: false` then lists at once and each device's `device_status` follows. A key
  acts on touch-down, arrows and volume repeat while held, and keys pressed while one is on its way go
  together in the next `press_keys`, in order. Power, mute and volume show at once and go back if the call
  fails. A device is asked again 1.2 seconds after the last thing done to it, and the open one every 10.
  A key press that worked says nothing, since the TV shows it; anything else shows what the tool said.
- Claude Code on each computer has it as the user-scoped MCP server `devices`. The device check
  (`DEVICE_TOOLS` in `ops/services/device_checks/DeviceToolsService.py`) puts back an entry that is missing or changed:
  - the Pi: stdio, `~/sunday-devices/venv/bin/python ~/sunday-devices/DeviceMCPServer.py`.
  - the Mac: the same through `/usr/bin/ssh -o BatchMode=yes sunday`. Its Tailscale runs in userspace with no
    route to the tailnet, so it can't reach the HTTP port; its SSH goes through the SOCKS proxy.
  - the PC: HTTP, `http://sunday.tail1f78d7.ts.net:8796/mcp`. Windows OpenSSH doesn't pass an open
    pipe through to a remote command, so stdio over SSH hangs there.

`deploy/deploy-devices.sh` copies `devices/` into `~/sunday-devices`, keeps `venv/` on
`devices/requirements.txt`, installs the `sunday-devices` service and restarts it when code changed. Log: `~/sunday-devices/devices.log`, one line per command that changed something.
