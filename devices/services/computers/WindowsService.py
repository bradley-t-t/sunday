"""The Windows PC over SSH. SSH runs outside the signed-in desktop, so anything the person at the
screen should see or hear (a page, an app, the volume, a lock) runs through the scheduled task
SundayDevice, which runs as the signed-in user on the desktop."""

import time
import uuid

from services.connections.ConnectionService import powershell, ssh, wake_on_lan
from utils.devices.DeviceUtility import DeviceError, last_json

STATUS = r"""
$os = Get-CimInstance Win32_OperatingSystem
$user = [bool](Get-Process explorer -ErrorAction SilentlyContinue)
$locked = $user -and [bool](Get-Process LogonUI -ErrorAction SilentlyContinue)
$up = (Get-Date) - $os.LastBootUpTime
[pscustomobject]@{ user = $user; locked = $locked; uptime_hours = [math]::Round($up.TotalHours, 1) } | ConvertTo-Json -Compress
"""

# Runs a script on the signed-in desktop. Each action is a file of its own and the task queues its starts, so
# two at once both run, in the order they arrive. One left over from a failed start is dropped after two minutes.
ON_DESKTOP = r"""
if (-not (Get-Process explorer -ErrorAction SilentlyContinue)) { 'nobody'; exit }
$dir = Join-Path $env:LOCALAPPDATA 'Sunday\actions'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$file = Join-Path $dir '__NAME__'
Set-Content -Path "$file.tmp" -Encoding UTF8 -Value @'
__SCRIPT__
'@
Rename-Item "$file.tmp" "$file.ps1"
$t = Get-ScheduledTask -TaskName SundayDevice -ErrorAction SilentlyContinue
if ("$($t.Settings.MultipleInstances)" -ne 'Queue') { 'setup'; exit }
Start-ScheduledTask -TaskName SundayDevice
'started'
"""

# Makes the task, for whoever SSH signs in as, and starts it. A script of its own, to leave room for an action
# under cmd.exe's limit on a command. The task also runs device-action.ps1, which a process still on the older
# code writes. The one there now goes first, once the older task has run it, so it never runs twice.
SETUP = r"""
$t = Get-ScheduledTask -TaskName SundayDevice -ErrorAction SilentlyContinue
for ($n = 0; $t.State -eq 'Running' -and $n -lt 50; $n++) {
  Start-Sleep -Milliseconds 200
  $t = Get-ScheduledTask -TaskName SundayDevice -ErrorAction SilentlyContinue
}
if ("$($t.Settings.MultipleInstances)" -ne 'Queue') {
  $old = Get-Item (Join-Path $env:LOCALAPPDATA 'Sunday\device-action.ps1') -ErrorAction SilentlyContinue
  if ($t -and $old -and (Get-ScheduledTaskInfo -TaskName SundayDevice).LastRunTime.AddSeconds(1) -gt $old.LastWriteTime) { Remove-Item $old.FullName }
  $run = 'Get-ChildItem "$env:LOCALAPPDATA\Sunday\device-action.ps1", "$env:LOCALAPPDATA\Sunday\actions\*.ps1" -ErrorAction SilentlyContinue | Sort-Object Name | % { try { $s = [IO.File]::ReadAllText($_.FullName); Remove-Item $_.FullName -ErrorAction Stop; if ($_.LastWriteTime -gt (Get-Date).AddMinutes(-2)) { & ([scriptblock]::Create($s)) } } catch {} }'
  $code = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($run))
  $a = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -EncodedCommand $code"
  $p = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
  $s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances Queue -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
  Register-ScheduledTask -TaskName SundayDevice -Action $a -Principal $p -Settings $s -Force | Out-Null
}
Start-ScheduledTask -TaskName SundayDevice
"""

VOLUME_KEYS = "$w = New-Object -ComObject WScript.Shell; "


class WindowsService:
    def __init__(self, device: dict):
        self.device = device
        self.name = device["name"]
        self.host = device["ssh"]

    def _ps(self, script: str, timeout: float = 30) -> str:
        code, out = powershell(self.host, script, timeout)
        if code == 255:
            raise DeviceError(f"The {self.name} isn't answering. It's off or asleep.")
        if code != 0:
            raise DeviceError(f"The {self.name} refused that: {out[-200:]}")
        return out

    def _desktop(self, script: str) -> None:
        if "'@" in script:
            raise DeviceError("That text can't be passed to the desktop safely.")
        name = f"{time.time_ns()}-{uuid.uuid4().hex[:8]}"
        out = self._ps(ON_DESKTOP.replace("__NAME__", name).replace("__SCRIPT__", script)).strip()
        if out.endswith("nobody"):
            raise DeviceError(f"Nobody is signed in on the {self.name}, so there's no desktop to do that on.")
        if out.startswith("setup"):
            self._ps(SETUP)

    def status(self) -> dict:
        code, out = powershell(self.host, STATUS, 20)
        if code == 255:
            return {"device": self.device["id"], "name": self.name, "online": False, "power": "off or asleep",
                    "say": f"The {self.name} isn't answering, so it's off or asleep."}
        s = last_json(out)
        if s is None:
            raise DeviceError(f"The {self.name} answered oddly: {out[-200:]}")
        signed = bool(s.get("user"))
        say = (f"The {self.name} is on, {'at the sign-in screen' if not signed else ('locked' if s['locked'] else 'signed in')}, "
               f"up {s['uptime_hours']} hours.")
        return {"device": self.device["id"], "name": self.name, "online": True, "power": "on", "signed_in": signed,
                "locked": s["locked"], "uptime_hours": s["uptime_hours"], "say": say}

    def power(self, action: str) -> dict:
        if action in ("on", "wake"):
            if ssh(self.host, "ver", 10)[0] == 0:
                return {"ok": True, "say": f"The {self.name} is already on."}
            wake_on_lan(self.device.get("mac", []))
            for _ in range(20):
                time.sleep(4)
                if ssh(self.host, "ver", 8)[0] == 0:
                    return {"ok": True, "say": f"The {self.name} is awake."}
            raise DeviceError(f"The {self.name} didn't wake. Wake-on-LAN may be off in its network adapter or BIOS.")
        if action == "lock":
            self._desktop("rundll32.exe user32.dll,LockWorkStation")
            return {"ok": True, "say": f"The {self.name} is locked."}
        if action == "screen_off":
            self._desktop("Add-Type -Name M -Namespace W -MemberDefinition '[DllImport(\"user32.dll\")] public static extern int "
                          "SendMessage(int h,int m,int w,int l);'; [W.M]::SendMessage(0xFFFF,0x0112,0xF170,2)")
            return {"ok": True, "say": f"The {self.name}'s screen is off."}
        commands = {
            "sleep": ("rundll32.exe powrprof.dll,SetSuspendState 0,1,0", "is going to sleep"),
            "restart": ("shutdown /r /t 5", "is restarting"),
            "shutdown": ("shutdown /s /t 5", "is shutting down"),
            "off": ("shutdown /s /t 5", "is shutting down"),
        }
        if action not in commands:
            raise DeviceError(f"The {self.name} can wake, sleep, lock, screen_off, restart or shutdown.")
        command, said = commands[action]
        code, out = ssh(self.host, command, 15)
        if code == 255 and action != "sleep":
            raise DeviceError(f"The {self.name} isn't answering. It's off or asleep.")
        return {"ok": True, "say": f"The {self.name} {said}."}

    def volume(self, action: str, amount: int | None = None) -> dict:
        # Each volume key moves Windows by 2.
        if action == "set":
            level = max(0, min(int(amount or 0), 100))
            self._desktop(VOLUME_KEYS + f"1..50 | % {{ $w.SendKeys([char]174) }}; 1..{level // 2} | % {{ $w.SendKeys([char]175) }}"
                          if level >= 2 else VOLUME_KEYS + "1..50 | % { $w.SendKeys([char]174) }")
            return {"ok": True, "say": f"The {self.name}'s volume is {level}."}
        if action in ("up", "down"):
            presses = max(1, int(amount or 10) // 2)
            self._desktop(VOLUME_KEYS + f"1..{presses} | % {{ $w.SendKeys([char]{175 if action == 'up' else 174}) }}")
            return {"ok": True, "say": f"The {self.name}'s volume is {action} {presses * 2}."}
        if action in ("mute", "unmute"):
            self._desktop(VOLUME_KEYS + "$w.SendKeys([char]173)")
            return {"ok": True, "say": f"The {self.name}'s mute is toggled."}
        raise DeviceError(f"Volume on the {self.name} goes up, down, mute or set.")

    def keys(self, keys: list[str]) -> dict:
        raise DeviceError(f"The {self.name} has no remote buttons. Open an app or a page on it instead.")

    def apps(self) -> list[dict]:
        out = self._ps("Get-StartApps | Select-Object -ExpandProperty Name")
        return [{"id": n, "name": n, "type": "app"} for n in sorted(set(filter(None, out.splitlines())))]

    def open(self, target: str) -> dict:
        quoted = target.replace("'", "''")
        if "://" in target or target.startswith("www."):
            url = quoted if "://" in target else "https://" + quoted
            self._desktop(f"Start-Process '{url}'")
            return {"ok": True, "say": f"It's open on the {self.name}."}
        self._desktop(f"$app = Get-StartApps | Where-Object {{ $_.Name -like '*{quoted}*' }} | Select-Object -First 1; "
                      f"if ($app) {{ Start-Process \"shell:AppsFolder\\$($app.AppID)\" }} else {{ Start-Process '{quoted}' }}")
        return {"ok": True, "say": f"{target} is opening on the {self.name}."}

    def type_text(self, text: str) -> dict:
        raise DeviceError(f"I don't type into the {self.name}'s apps blind. Open the thing you want instead.")

    def notify(self, message: str) -> dict:
        text = message.replace('"', "'")
        code, out = ssh(self.host, f'msg * /TIME:60 "{text}"', 15)
        if code != 0:
            raise DeviceError(f"The {self.name} wouldn't show it: {out[-200:]}")
        return {"ok": True, "say": f"It's on the {self.name}'s screen."}
