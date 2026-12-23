#!/usr/bin/env python3
"""Checks and repairs Sunday on the Pi, PC, Mac and cube. A sleeping machine counts as offline, not broken.
The file list comes from main's popup/package.json `build.files`, so it follows any reorganization."""
import base64
import datetime as dt
import hashlib
import html
import json
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
DIR = HOME / "sunday-device-check"
STATE = DIR / "state.json"
REPORT = DIR / "report.md"
LOG = HOME / "routine-logs" / "sunday-device-check.log"
REPO = HOME / "voice-src" / "Sunday"
DEVICES = HOME / "sunday-devices"
BRANCH = "origin/main"
# voice-autodeploy.sh fetches this checkout every minute; two fetches at once make git refuse the
# ref update ("cannot lock ref"), so both wait on this lock.
FETCH_LOCK = HOME / "routine-logs" / "sunday-src-fetch.lock"
# App code from build.files is compared, except host.json, which is baked in at build.
SKIP_CODE = ("host.json",)
CODE_EXT = (".js", ".html", ".css", ".woff2")
# Resources compared, by their shipped (`to`) names. The Mac's ear runs outside the app's code: its
# Python as shipped, and the audio helper's source, shipped beside the binary so a change is seen.
SHIPPED_RES = {"win": ["audio-playing.ps1", "icon.ico"], "mac": ["ear/mac_ear.py", "ear/mac_presence.py", "ear-audio.swift"]}
WIN = "trentons-desktop"
MAC = "trenton-mac"
MINI = "trenton-mini"
try:
    CUBE_IP = json.loads((HOME / ".config" / "owner" / "owner.json").read_text())["cube"]["lan_ip"]
except (OSError, ValueError, KeyError):
    CUBE_IP = ""                   # check_cube reports it
WIN_STAGE = "C:/Users/trent/AppData/Local/Temp/sunday-deploy"
SIGNED_OUT = "nobody is signed in, so there is no desktop to run Sunday on; it starts at sign-in"
OFFLINE = "offline (asleep or off), nothing to check"
# cmd.exe on the PC refuses a line of about 8,170 characters.
WIN_COMMAND_MAX = 8000
SSH = ["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes"]
# Claude Code on each machine has the device manager as its `devices` tools: the same entry the chat
# window's replies get (popup/services/chats/ChatDeviceService.js), so the voice, the chats, the local model
# and every Claude Code reach the one device registry on the Pi. One missing or changed is put back.
DEVICE_PY, DEVICE_SERVER = "/home/sunday/sunday-devices/venv/bin/python", "/home/sunday/sunday-devices/DeviceMCPServer.py"
DEVICE_TOOLS = {
    "pi": ({"type": "stdio", "command": DEVICE_PY, "args": [DEVICE_SERVER]}, ["--", DEVICE_PY, DEVICE_SERVER]),
    "mac": ({"type": "stdio", "command": "/usr/bin/ssh", "args": ["-o", "BatchMode=yes", "sunday", DEVICE_PY, DEVICE_SERVER]},
            ["--", "/usr/bin/ssh", "-o", "BatchMode=yes", "sunday", DEVICE_PY, DEVICE_SERVER]),
    "pc": ({"type": "http", "url": "http://sunday.tail1f78d7.ts.net:8796/mcp"},
           ["--transport", "http", "http://sunday.tail1f78d7.ts.net:8796/mcp"]),
}
READ_TOOLS = "import json,pathlib;print(json.dumps(json.loads((pathlib.Path.home()/'.claude.json').read_text()).get('mcpServers',{}).get('devices')))"
# A problem the check could not repair that has lasted this long goes in the run's ROUTINE-STATUS
# line, so routine-run.py files a ticket; most last one or two checks while an app restarts.
LASTING = 15 * 60


def now():
    return dt.datetime.now().astimezone()


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(f"{now().isoformat(timespec='seconds')} {msg}\n")


def run(cmd, timeout=60, inp=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=inp)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timed out"


def ps_error(out):
    """What went wrong, from the XML PowerShell writes its errors in, without the script position after it."""
    text = html.unescape("".join(re.findall(r'<S S="Error">(.*?)</S>', out, re.S)))
    text = re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), text)
    text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return " ".join(re.split(r"^At line:", text, maxsplit=1, flags=re.M)[0].split())[:200]


def ps(script, timeout=180):
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    command = f"powershell -NoProfile -NonInteractive -EncodedCommand {enc}"
    if len(command) > WIN_COMMAND_MAX:
        return 1, f"the command for the PC is {len(command):,} characters, over the {WIN_COMMAND_MAX:,} it can take, so it was not sent"
    rc, out = run(SSH + [WIN, command], timeout)
    lines = [l for l in out.splitlines() if not l.startswith("#< CLIXML") and not l.startswith("<Objs")]
    if rc != 0:
        lines.append(ps_error(out))
    return rc, "\n".join(lines).strip()


def last_json(out):
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return None


def popup_file(path):
    """A file of main's popup/, or None when it isn't there."""
    p = subprocess.run(["git", "-C", str(REPO), "show", f"{BRANCH}:popup/{path}"], capture_output=True)
    return p.stdout if p.returncode == 0 else None


def glob_re(pattern):
    """electron-builder style glob -> regex: ** spans folders, * stays inside one."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


def matches(path, patterns):
    return any(glob_re(p).match(path) for p in patterns)


def res_source(entries, shipped):
    """Where in popup/ a shipped resource comes from, per extraResources (file or folder entries)."""
    for e in entries:
        if isinstance(e, str):
            e = {"from": e, "to": e}
        to, frm = e.get("to", e.get("from")), e.get("from")
        if to == shipped:
            return frm
        if shipped.startswith(to.rstrip("/") + "/"):
            return frm.rstrip("/") + "/" + shipped[len(to.rstrip("/")) + 1:]
    return None


def main_popup():
    """(tree, app code paths, files, resources) of main's popup/, all read from main itself.
    files: code path -> bytes, and "res:<mac shipped name>" -> bytes; res: win shipped name -> bytes."""
    run(["flock", "-w", "150", str(FETCH_LOCK),
         "git", "-C", str(REPO), "fetch", "-q", "origin", "main"], 180)
    rc, tree = run(["git", "-C", str(REPO), "rev-parse", f"{BRANCH}:popup"])
    try:
        build = json.loads(popup_file("package.json") or b"{}").get("build", {})
    except ValueError:
        build = {}
    _, listing = run(["git", "-C", str(REPO), "ls-tree", "-r", "--name-only", BRANCH, "popup/"])
    tracked = [l[len("popup/"):] for l in listing.splitlines() if l.startswith("popup/")]
    app = sorted(f for f in tracked if matches(f, build.get("files", [])) and not matches(f, SKIP_CODE))
    files = {n: popup_file(n) for n in app}
    res = {}
    for name in SHIPPED_RES["win"]:
        src = res_source(build.get("win", {}).get("extraResources", []), name)
        res[name] = popup_file(src) if src else None
    for name in SHIPPED_RES["mac"]:
        src = res_source(build.get("mac", {}).get("extraResources", []), name)
        files["res:" + name] = popup_file(src) if src else None
    return (tree.strip() if rc == 0 and app else None), app, files, res


def sha(b):
    return hashlib.sha256(b).hexdigest().upper()


def check_pi():
    out = {"name": "Pi", "online": True, "problems": [], "fixed": []}
    for svc in ("voice-assistant", "sunday-car", "sunday-devices"):
        rc, st = run(["systemctl", "is-active", svc])
        if st.strip() != "active":
            run(["sudo", "-n", "systemctl", "restart", svc], 90)
            rc, st = run(["systemctl", "is-active", svc])
            if st.strip() == "active":
                out["fixed"].append(f"{svc} was down; restarted")
            else:
                out["problems"].append(f"{svc} is {st.strip()} and would not restart")
    rc, st = run(["ss", "-ltn", "sport = :8794"])
    if ":8794" not in st:
        out["problems"].append("voice server is not listening on 8794")
    try:
        ping = urllib.request.Request("http://127.0.0.1:8796/mcp", method="POST", headers={"Content-Type": "application/json"},
                                      data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode())
        with urllib.request.urlopen(ping, timeout=10) as r:
            if json.loads(r.read()).get("result") != {}:
                out["problems"].append("the device manager (sunday-devices, :8796) answered a ping wrongly")
    except Exception as e:
        out["problems"].append(f"the device manager (sunday-devices, :8796) did not answer a ping: {e}")
    # A TV or computer that joined the house with no registry entry can't be named to the device
    # manager. Each one is its own problem, so one that stays 15 minutes is raised and a ticket asks
    # for its entry in ~/.config/owner/devices.json.
    rc, st = run([str(DEVICES / "venv" / "bin" / "python"), str(DEVICES / "services" / "devices" / "DeviceService.py"), "unknown"], 90)
    found = last_json(st)
    if rc != 0 or found is None:
        out["problems"].append(f"the new device check (DeviceService.py unknown) failed: {st.strip()[-300:]}")
    else:
        for f in found.get("unknown") or []:
            out["problems"].append(f"{f['say']} is in the house with no entry in ~/.config/owner/devices.json")
    # A service that no longer accepts the sign-in kept for it takes its devices away until it has a new one.
    rc, st = run([str(DEVICES / "venv" / "bin" / "python"), str(DEVICES / "services" / "devices" / "DeviceService.py"), "signins"], 90)
    kept = last_json(st)
    if rc != 0 or kept is None:
        out["problems"].append(f"the sign-in check (DeviceService.py signins) failed: {st.strip()[-300:]}")
    else:
        out["problems"] += [r["say"] for r in kept.get("refused") or []]
    # Who is home, and the thermostats set by it. A reading takes about 20 seconds when one is due, and
    # the first after the reader changes compiles it on the Mac mini.
    rc, st = run([str(DEVICES / "venv" / "bin" / "python"), str(DEVICES / "services" / "presences" / "PresenceService.py"), "tick"], 400)
    house = last_json(st)
    if rc != 0 or house is None:
        out["problems"].append(f"setting the thermostats by who is home (PresenceService.py tick) failed: {st.strip()[-300:]}")
    else:
        out["problems"] += house.get("problems") or []
    device_tools(out, "pi", lambda: last_json(run([sys.executable, "-c", READ_TOOLS])[1]),
                 lambda args: run([str(HOME / ".local" / "bin" / "claude"), *args], 60))
    try:
        with urllib.request.urlopen("https://sunday.tail1f78d7.ts.net/car/health", timeout=20) as r:
            ok = json.loads(r.read()).get("ok")
        if not ok:
            out["problems"].append("/car/health (the iPhone's way in) answered but not ok")
    except Exception as e:
        out["problems"].append(f"/car/health (the iPhone's way in) did not answer: {e}")
    return out


def device_tools(out, where, read, claude):
    """Puts the machine's `devices` tools back when they are missing or not DEVICE_TOOLS' entry. read() gives
    the entry or None; claude(args) runs that machine's Claude Code command line."""
    want, add = DEVICE_TOOLS[where]
    have = read()
    if isinstance(have, dict) and all(have.get(k) == v for k, v in want.items()):
        return
    claude(["mcp", "remove", "-s", "user", "devices"])
    claude(["mcp", "add", "-s", "user", "devices", *add])
    now_ = read()
    if isinstance(now_, dict) and all(now_.get(k) == v for k, v in want.items()):
        out["fixed"].append(f"Claude Code's devices tools were {'missing' if have is None else 'changed'}; put them back")
    else:
        out["problems"].append("Claude Code's devices tools are missing or changed and could not be put back")


def clients_on_8794():
    rc, st = run(["ss", "-tn", "state", "established", "( sport = :8794 )"])
    return st


# A reply in the chat is written in a Sunday.exe of its own (popup/services/chats/ChatHostService.js), with
# one more for its web search (ChatSearchService.js). Neither is the app: it says nothing about the app running, and a restart leaves it alone.
WIN_REPLIES = """$replies = @(Get-CimInstance Win32_Process -Filter "name='Sunday.exe'" | ? { $_.CommandLine -match 'Chat(Host|Search)Service' } | % ProcessId)"""
WIN_APP = "Get-Process Sunday -ErrorAction SilentlyContinue | ? { $replies -notcontains $_.Id }"

WIN_PROBE = r"""
$ErrorActionPreference = 'SilentlyContinue'
__REPLIES__
$ids = @(__APP__ | % Id)
$desk = @(Get-Process explorer).Count
$conn = @(Get-NetTCPConnection -State Established | ? { $ids -contains $_.OwningProcess -and $_.RemotePort -eq 8794 })
$w = @(Get-CimInstance Win32_Process -Filter "name='powershell.exe'" | % CommandLine | Select-String -Pattern 'audio-playing' | % { $_.Matches[0].Value })
[pscustomobject]@{ signedin = $desk; running = $ids.Count; writing = $replies.Count; connected = $conn.Count; watchers = ($w | Sort-Object -Unique) } | ConvertTo-Json -Compress
""".replace("__REPLIES__", WIN_REPLIES).replace("__APP__", WIN_APP)

WIN_HASHES = r"""
$ErrorActionPreference = 'SilentlyContinue'
$res = "$env:LOCALAPPDATA\Programs\Sunday\resources"
$tmp = "$env:TEMP\sunday-check-x"
Remove-Item $tmp -Recurse -Force
& npx.cmd -y @electron/asar extract "$res\app.asar" $tmp 2>$null | Out-Null
$h = @{}
foreach ($f in @(__FILES__)) { $p = Join-Path $tmp $f; if (Test-Path $p) { $h[$f] = (Get-FileHash $p).Hash } else { $h[$f] = '' } }
foreach ($f in @(__RES__)) { $p = Join-Path $res $f; if (Test-Path $p) { $h['res:' + $f] = (Get-FileHash $p).Hash } else { $h['res:' + $f] = '' } }
$root = (Resolve-Path $tmp).Path
$h['__installed__'] = @(Get-ChildItem $tmp -Recurse -File | % { $_.FullName.Substring($root.Length + 1).Replace('\', '/') })
Remove-Item $tmp -Recurse -Force
$h | ConvertTo-Json -Compress
"""

# The stage holds only changed files, so it is copied whole: naming each would outgrow the command line.
WIN_DEPLOY = r"""
$ErrorActionPreference = 'Stop'
$res = "$env:LOCALAPPDATA\Programs\Sunday\resources"
$stage = "$env:TEMP\sunday-deploy"
$x = "$stage\x"
if (Test-Path $x) { Remove-Item $x -Recurse -Force }
& npx.cmd -y @electron/asar extract "$res\app.asar" $x 2>$null | Out-Null
if (-not (Test-Path "$x\main.js")) { throw 'could not open the installed app.asar' }
if (@(Get-ChildItem "$stage\app" -Recurse -Force -File).Count -ne __APPCOUNT__) { throw 'the stage does not hold exactly the files sent' }
Copy-Item "$stage\app\*" $x -Recurse -Force
foreach ($f in @(__APPGONE__)) { Remove-Item (Join-Path $x $f) -Force -ErrorAction SilentlyContinue }
Get-ChildItem $x -Recurse -Directory | Sort-Object { $_.FullName.Length } -Descending | ? { -not (Get-ChildItem $_.FullName -Force) } | Remove-Item -Force
if (Test-Path "$stage\app.asar.new") { Remove-Item "$stage\app.asar.new" -Force }
& npx.cmd -y @electron/asar pack $x "$stage\app.asar.new" 2>$null | Out-Null
if (-not (Test-Path "$stage\app.asar.new")) { throw 'packing the new app.asar failed' }
# The icon Windows shows is inside Sunday.exe, so a new one is written into a copy of it.
$icon = @(__RESCHANGED__) -contains 'icon.ico'
$exe = "$env:LOCALAPPDATA\Programs\Sunday\Sunday.exe"
if ($icon) {
  & npx.cmd -y resedit-cli --in $exe --out "$exe.new" --allow-shrink --icon "1,$stage\res\icon.ico" 2>$null | Out-Null
  if (-not (Test-Path "$exe.new")) { throw 'writing the new icon into Sunday.exe failed' }
}
Get-Process Sunday -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2
$stamp = Get-Date -Format 'yyyyMMdd-HHmm'
Copy-Item "$res\app.asar" "$res\app.asar.bak-$stamp" -Force
Copy-Item "$stage\app.asar.new" "$res\app.asar" -Force
foreach ($f in @(__RESCHANGED__)) {
  if (Test-Path "$res\$f") { Copy-Item "$res\$f" "$res\$f.bak-$stamp" -Force }
  Copy-Item "$stage\res\$f" "$res\$f" -Force
}
if ($icon) { Move-Item "$exe.new" $exe -Force; & ie4uinit.exe -show }
Start-ScheduledTask -TaskName Sunday -ErrorAction SilentlyContinue
Start-Sleep -Seconds 8
# Only this change's backups stay, and only the scripts that are still shipped.
Get-ChildItem $res -Filter '*.bak*' | ? { $_.Name -notlike "*.bak-$stamp" } | Remove-Item -Force -ErrorAction SilentlyContinue
Get-ChildItem $res -Filter '*.ps1' | ? { @(__SHIPPED__) -notcontains $_.Name } | Remove-Item -Force -ErrorAction SilentlyContinue
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
[pscustomobject]@{ ok = $true; running = @(Get-Process Sunday -ErrorAction SilentlyContinue).Count; backup = "app.asar.bak-$stamp" } | ConvertTo-Json -Compress
"""


def ps_list(names):
    return ",".join("'" + n + "'" for n in names) if names else ""


def check_windows(state, tree, app, files, res):
    out = {"name": "Windows PC", "online": False, "problems": [], "fixed": []}
    rc, txt = ps(WIN_PROBE, 60)
    probe = last_json(txt)
    if probe is None:
        out["note"] = OFFLINE
        return out
    out["online"] = True
    device_tools(out, "pc", lambda: last_json(ps("(Get-Content \"$env:USERPROFILE\\.claude.json\" -Raw | ConvertFrom-Json).mcpServers.devices | ConvertTo-Json -Compress -Depth 5", 60)[1]),
                 lambda args: ps("& \"$env:USERPROFILE\\.local\\bin\\claude.exe\" " + " ".join(args), 60))
    if not probe.get("running") and not probe.get("signedin"):
        out["note"] = SIGNED_OUT
    elif not probe.get("running"):
        ps("Start-ScheduledTask -TaskName Sunday; Start-Sleep -Seconds 10", 60)
        probe = last_json(ps(WIN_PROBE, 60)[1]) or {}
        if probe.get("running"):
            out["fixed"].append("Sunday wasn't running; started it")
        else:
            out["problems"].append("Sunday isn't running and would not start")
    elif not probe.get("connected"):
        if state.get("win_disconnected"):
            ps(f"{WIN_REPLIES}; {WIN_APP} | Stop-Process -Force; Start-Sleep 2; Start-ScheduledTask -TaskName Sunday; Start-Sleep 12", 60)
            probe = last_json(ps(WIN_PROBE, 60)[1]) or {}
            if probe.get("connected"):
                out["fixed"].append("Sunday was running but not connected to the Pi; restarted it")
            else:
                out["problems"].append("Sunday is not connected to the Pi, even after a restart")
        else:
            out["problems"].append("Sunday is running but not connected to the Pi (restarts it if still so next check)")
    state["win_disconnected"] = bool(probe.get("running")) and not probe.get("connected")
    watchers = probe.get("watchers") or []
    if isinstance(watchers, str):
        watchers = [watchers]
    if probe.get("running"):
        missing = [w for w in ("audio-playing",) if w not in watchers]
        if missing:
            out["problems"].append("watchers not running: " + ", ".join(missing))

    # Code: compared when main's popup moves, and once a day regardless. An update takes the app's file
    # out from under a reply being written, so it waits for the next check without one.
    day = now().strftime("%Y-%m-%d")
    if tree and not probe.get("writing") and (state.get("win_tree") != tree or state.get("win_day") != day):
        script = WIN_HASHES.replace("__FILES__", ps_list(app)).replace("__RES__", ps_list(SHIPPED_RES["win"]))
        _, txt = ps(script, 240)
        have = last_json(txt)
        if have is None:
            out["problems"].append("couldn't read the installed app's code to compare it with main: " + (txt[-300:] or "no answer"))
        else:
            app_changed = [n for n in app if files.get(n) is not None and have.get(n) != sha(files[n])]
            res_changed = [n for n in SHIPPED_RES["win"] if res.get(n) is not None and have.get("res:" + n) != sha(res[n])]
            installed = have.get("__installed__") or []
            if isinstance(installed, str):
                installed = [installed]
            # Code main no longer ships (an old flat app.js after a move) leaves the asar.
            app_gone = sorted(n for n in installed if n.endswith(CODE_EXT) and n not in app
                              and not n.startswith("node_modules/"))
            if app_changed or res_changed or app_gone:
                what = ", ".join(app_changed + res_changed + ["-" + n for n in app_gone])
                ok, msg = deploy_windows(files, res, app_changed, res_changed, app_gone)
                if ok:
                    out["fixed"].append("updated the app to main (" + what + ") and restarted it; " + msg)
                    state["win_tree"], state["win_day"] = tree, day
                else:
                    out["problems"].append("app is behind main (" + what + ") and the update failed: " + msg)
            else:
                state["win_tree"], state["win_day"] = tree, day
    out["code"] = "matches main" if state.get("win_tree") == tree else "not confirmed"
    return out


def deploy_windows(files, res, app_changed, res_changed, app_gone):
    stage = DIR / "win-stage"
    run(["rm", "-rf", str(stage)])
    (stage / "app").mkdir(parents=True)
    (stage / "res").mkdir(parents=True)
    for n in app_changed:
        (stage / "app" / n).parent.mkdir(parents=True, exist_ok=True)
        (stage / "app" / n).write_bytes(files[n])
    for n in res_changed:
        (stage / "res" / n).parent.mkdir(parents=True, exist_ok=True)
        (stage / "res" / n).write_bytes(res[n])
    ps(f"New-Item -ItemType Directory -Force '{WIN_STAGE}' | Out-Null; Remove-Item '{WIN_STAGE}\\app','{WIN_STAGE}\\res' -Recurse -Force -ErrorAction SilentlyContinue", 60)
    rc, txt = run(["scp", "-q", "-r", "-o", "ConnectTimeout=10", str(stage / "app"), str(stage / "res"), f"{WIN}:{WIN_STAGE}/"], 180)
    if rc != 0:
        return False, "copy to the PC failed: " + txt.strip()[:200]
    script = (WIN_DEPLOY.replace("__APPCOUNT__", str(len(app_changed))).replace("__APPGONE__", ps_list(app_gone))
              .replace("__RESCHANGED__", ps_list(res_changed)).replace("__SHIPPED__", ps_list(SHIPPED_RES["win"])))
    rc, txt = ps(script, 400)
    res_json = last_json(txt)
    if not res_json or not res_json.get("ok"):
        return False, txt.strip()[-300:]
    log(f"windows deploy: {app_changed + res_changed} removed {app_gone} backup {res_json.get('backup')}")
    return True, f"backup {res_json.get('backup')}"


MAC_PROBE = r"""
pgrep -qx Sunday && echo running=1 || echo running=0
nc -z -G 3 127.0.0.1 18794 >/dev/null 2>&1 && echo tunnel=1 || echo tunnel=0
"""


def mac_probe():
    rc, txt = run(SSH + [MAC, MAC_PROBE], 40)
    if "running=" not in txt:
        return None
    return {k: v == "1" for k, v in (l.split("=", 1) for l in txt.splitlines() if "=" in l and l.split("=", 1)[0] in ("running", "tunnel"))}


def check_mac(state, tree, app, files):
    out = {"name": "Mac", "online": False, "problems": [], "fixed": []}
    p = mac_probe()
    if p is None:
        out["note"] = OFFLINE
        return out
    out["online"] = True
    device_tools(out, "mac", lambda: last_json(run(SSH + [MAC, f"python3 -c \"{READ_TOOLS}\""], 30)[1]),
                 lambda args: run(SSH + [MAC, "~/.local/bin/claude " + " ".join(args)], 60))
    if not p.get("running"):
        # Opening an app that is gone can't work, and the code check below can't read it either, so a
        # missing app is installed from main here.
        if "app=0" in run(SSH + [MAC, "test -d /Applications/Sunday.app && echo app=1 || echo app=0"], 30)[1]:
            ok, msg = deploy_mac()
            p = mac_probe() or {}
            if ok and p.get("running"):
                out["fixed"].append("Sunday was missing from Applications; installed main's app")
            else:
                out["problems"].append("Sunday is missing from Applications and could not be reinstalled: " + msg)
        else:
            run(SSH + [MAC, "open -a /Applications/Sunday.app; sleep 10"], 60)
            p = mac_probe() or {}
            if p.get("running"):
                out["fixed"].append("Sunday wasn't running; opened it")
            else:
                out["problems"].append("Sunday isn't running and would not open")
    elif not p.get("tunnel"):
        if state.get("mac_tunnel_down"):
            run(SSH + [MAC, "osascript -e 'quit app \"Sunday\"'; sleep 3; pkill -x Sunday; sleep 1; open -a /Applications/Sunday.app; sleep 15"], 60)
            p = mac_probe() or {}
            if p.get("tunnel"):
                out["fixed"].append("Sunday's tunnel to the Pi was down; restarted the app")
            else:
                out["problems"].append("Sunday's tunnel to the Pi is down, even after a restart")
        else:
            out["problems"].append("Sunday's tunnel to the Pi isn't answering (restarts the app if still so next check)")
    state["mac_tunnel_down"] = bool(p.get("running")) and not p.get("tunnel")

    day = now().strftime("%Y-%m-%d")
    if tree and (state.get("mac_popup") != tree or state.get("mac_day") != day):
        names = " ".join(app)
        res_names = " ".join(SHIPPED_RES["mac"])
        cmd = ("export PATH=/opt/homebrew/bin:$PATH; t=$(mktemp -d); "
               "npx -y @electron/asar extract /Applications/Sunday.app/Contents/Resources/app.asar $t/x >/dev/null 2>&1; "
               f"cd $t/x 2>/dev/null && for f in {names}; do echo \"$f $(shasum -a 256 $f 2>/dev/null | cut -d' ' -f1)\"; done; rm -rf $t; "
               f"cd /Applications/Sunday.app/Contents/Resources && for f in {res_names}; do echo \"res:$f $(shasum -a 256 $f 2>/dev/null | cut -d' ' -f1)\"; done")
        rc, txt = run(SSH + [MAC, cmd], 240)
        want = app + ["res:" + n for n in SHIPPED_RES["mac"]]
        have = {l.split()[0]: (l.split()[1].upper() if len(l.split()) > 1 else "") for l in txt.splitlines() if l.split() and l.split()[0] in want}
        if not any(have.get(n) for n in app):
            out["problems"].append("couldn't read the Mac app's code to compare it with main")
        else:
            behind = [n.removeprefix("res:") for n in want if files.get(n) is not None and have.get(n) != sha(files[n])]
            if behind:
                ok, msg = deploy_mac()
                if ok:
                    out["fixed"].append("Mac app was behind main (" + ", ".join(behind) + "); " + msg)
                    state["mac_popup"], state["mac_day"] = tree, day
                else:
                    out["problems"].append("Mac app is behind main (" + ", ".join(behind) + ") and the update failed: " + msg)
            else:
                state["mac_popup"], state["mac_day"] = tree, day
    out["code"] = "matches main" if state.get("mac_popup") == tree else "not confirmed"
    sync_mac_checkout(state, out)
    return out


# MacLivePullService falls back to this checkout's clients/MacLive.py, and the app deploy builds
# from a worktree. Fast-forward a clean main only; another branch or local edits are only reported.
MAC_CHECKOUT_SYNC = r"""
set -eu
export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
R=$HOME/Development/GitHub/AI/sunday
git -C "$R" fetch -q origin main
B=$(git -C "$R" symbolic-ref -q --short HEAD || true)
[ "$B" = main ] || { echo "skip=on ${B:-a detached head}, not main"; exit 0; }
git -C "$R" diff --quiet HEAD -- || { echo "skip=it has uncommitted edits"; exit 0; }
git -C "$R" merge -q --ff-only origin/main && echo "head=$(git -C "$R" rev-parse HEAD)"
"""


def sync_mac_checkout(state, out):
    """Keeps the Mac's primary sunday checkout on main; one ssh only when main has moved since it last matched."""
    rc, head = run(["git", "-C", str(REPO), "rev-parse", BRANCH])
    head = head.strip()
    if rc != 0 or not head or state.get("mac_checkout") == head:
        if state.get("mac_checkout_left"):
            out["checkout"] = state["mac_checkout_left"]
        return
    rc, txt = run(SSH + [MAC, "zsh -s"], 120, inp=MAC_CHECKOUT_SYNC)
    got = dict(l.split("=", 1) for l in txt.splitlines() if l.startswith(("head=", "skip=")))
    state.pop("mac_checkout_left", None)
    if got.get("head") == head:
        out["fixed"].append(f"the Mac's sunday checkout was moved to main ({head[:7]})")
        state["mac_checkout"] = head
    elif "skip" in got:
        out["checkout"] = state["mac_checkout_left"] = "the Mac's sunday checkout was left alone: " + got["skip"]
        state["mac_checkout"] = head
    elif "head" not in got:
        out["problems"].append("the Mac's sunday checkout could not be moved to main: " + (txt.strip()[-200:] or f"exit {rc}"))


MAC_DEPLOY = r"""
set -euo pipefail
export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
R=$HOME/Development/GitHub/AI/sunday
git -C "$R" fetch -q origin main
T=$(mktemp -d /tmp/sunday-mac.XXXXXX); W=$T/w
trap 'git -C "$R" worktree remove --force "$W" 2>/dev/null; rm -rf "$T"' EXIT
git -C "$R" worktree add -q --detach "$W" origin/main
cat > "$T/build.sh" <<'B'
set -e
W=$1; R=$2
# Never ad hoc: an ad hoc signature is new on every build, and macOS asks for the microphone and
# the system audio again after each one. No usable certificate, no update. A revoked or expired one
# still shows in the "valid" listing with a CSSMERR_ note, and macOS kills an app signed with it and
# moves it to the Trash, so those are skipped. Checked before the build, which takes minutes.
ID=$(security find-identity -v -p codesigning | grep -v CSSMERR_ | awk -F'"' '/Apple Development/ {print $2; exit}')
[ -n "$ID" ] || { echo "no usable Apple Development certificate in the keychain (revoked or expired ones are skipped)"; exit 1; }
cd "$W/popup"
# The checkout's modules only when they hold the build tool: an emptied folder still exists.
if cmp -s package-lock.json "$R/popup/package-lock.json" && [ -x "$R/popup/node_modules/.bin/electron-builder" ]; then
  ln -s "$R/popup/node_modules" node_modules
else
  npm ci --no-audit --no-fund >/dev/null 2>&1
fi
npm run -s dist:mac >/dev/null 2>&1
APP=$(ls -d dist/mac*/Sunday.app | head -1)
codesign --force --deep --sign "$ID" "$APP"
codesign --verify --deep --strict "$APP" || { echo "the build's signature does not verify"; exit 1; }
codesign -d -r- "$APP" 2>&1 | grep -q 'certificate leaf' || { echo "the build's signature isn't the certificate's"; exit 1; }
osascript -e 'quit app "Sunday"' >/dev/null 2>&1 || true
sleep 3; pkill -x Sunday || true; sleep 1
rm -rf /Applications/Sunday.app.previous
[ ! -e /Applications/Sunday.app ] || mv /Applications/Sunday.app /Applications/Sunday.app.previous
ditto "$APP" /Applications/Sunday.app
open -a /Applications/Sunday.app; sleep 10
if pgrep -qx Sunday && [ -d /Applications/Sunday.app ]; then
  rm -rf /Applications/Sunday.app.previous; echo deployed=1
else
  rm -rf /Applications/Sunday.app
  if [ -e /Applications/Sunday.app.previous ]; then
    mv /Applications/Sunday.app.previous /Applications/Sunday.app; open -a /Applications/Sunday.app
  fi
  echo deployed=0; exit 1
fi
B
cd "$W/clients/ios" && scripts/gui-run.sh zsh "$T/build.sh" "$W" "$R"
"""


def deploy_mac():
    """(ok, what happened): main's Mac app built, signed and put in /Applications on the Mac."""
    rc, txt = run(SSH + [MAC, "zsh -s"], 1200, inp=MAC_DEPLOY)
    if "deployed=1" in txt:
        log("mac deploy: main's app installed")
        return True, "updated the app to main and restarted it"
    return False, (txt.strip()[-300:] or f"exit {rc}")


def cube_answers():
    """Whether the cube is on the house network at all. Off the network there is nothing to restart.
    Its login is tried after the ping, so a cube that is up with ICMP blocked still counts as there."""
    rc, _ = run(["ping", "-c", "2", "-W", "2", CUBE_IP], 20)
    if rc == 0:
        return True
    try:
        with socket.create_connection((CUBE_IP, 22), timeout=5):
            return True
    except OSError:
        return False


def restart_cube():
    """(ok, what happened): the cube's agent restarted and back on the voice server.
    The cube takes the key the Mac mini deploys it with (`ssh cube`, deploy/deploy-cube.sh), so the
    restart goes through the Mac mini; the Pi has no login of its own and can't be given one while the
    cube is down."""
    rc, txt = run(SSH + [MINI, "ssh -o ConnectTimeout=10 -o BatchMode=yes cube '/etc/init.d/S99sunday restart'"], 120)
    if rc != 0:
        return False, (" ".join(txt.split())[-200:] or f"exit {rc}")
    # It reconnects as soon as its agent is up, so wait on the connection appearing, not on a clock.
    for _ in range(20):
        if f"{CUBE_IP}:" in clients_on_8794():
            return True, "back on the voice server"
        time.sleep(2)
    return False, "it restarted but did not come back on the voice server"


def check_cube(conns, state):
    out = {"name": "Cube (speaker)", "online": True, "problems": [], "fixed": []}
    if not CUBE_IP:
        out["problems"].append("the speaker can't be checked: cube.lan_ip is not in ~/.config/owner/owner.json")
        return out
    if f"{CUBE_IP}:" in conns:
        state["cube_restarted"] = False
        return out
    if not cube_answers():
        state["cube_restarted"] = False
        out["problems"].append("the speaker is off the house network: unplug its power and plug it back in")
        return out
    # On the network and not talking to the brain: its agent is wedged. One restart an outage, so a
    # cube that will not come back is reported instead of restarted every three minutes.
    if state.get("cube_restarted"):
        out["problems"].append("the speaker is on the house network but won't connect to the voice server: "
                               "restarting it didn't bring it back")
        return out
    state["cube_restarted"] = True
    ok, what = restart_cube()
    if ok:
        out["fixed"].append("the speaker had stopped talking to the voice server; restarted it")
    else:
        out["problems"].append("the speaker is on the house network but won't connect to the voice server: " + what)
    return out


def main():
    DIR.mkdir(parents=True, exist_ok=True)
    try:
        state = json.loads(STATE.read_text())
    except FileNotFoundError:
        state = {}
    except (OSError, ValueError) as e:
        log(f"state not read, started afresh: {type(e).__name__}: {e}")
        state = {}
    tree, app, files, res = main_popup()
    results = [check_pi()]
    results.append(check_windows(state, tree, app, files, res))
    results.append(check_mac(state, tree, app, files))
    results.append(check_cube(clients_on_8794(), state))
    # Each problem by its device and the words before any detail, so the same fault reads the same
    # from run to run, with the time it was first seen; a fault gone from this run is dropped.
    since = state.get("problems_since") or {}
    t = time.time()
    current = {f"{r['name']}: {p.split(': ', 1)[0].strip()}" for r in results for p in r["problems"]}
    state["problems_since"] = {k: since.get(k, t) for k in sorted(current)}
    lasting = [k for k, first in state["problems_since"].items() if t - first >= LASTING]
    STATE.write_text(json.dumps(state, indent=1))

    stamp = now().strftime("%b %-d, %Y %-I:%M %p CT")
    lines = ["# Sunday on every device", "", f"Last check: {stamp} (every 3 minutes; main popup {(tree or '?')[:7]})", ""]
    for r in results:
        if not r["online"]:
            status = "offline"
        elif r["problems"]:
            status = "NEEDS ATTENTION"
        else:
            status = "good"
        lines.append(f"## {r['name']}: {status}")
        if r.get("note"):
            lines.append(f"- {r['note']}")
        if r.get("code"):
            lines.append(f"- app code: {r['code']}")
        if r.get("checkout"):
            lines.append(f"- {r['checkout']}")
        for f in r["fixed"]:
            lines.append(f"- fixed: {f}")
        for p in r["problems"]:
            lines.append(f"- problem: {p}")
        lines.append("")
    REPORT.write_text("\n".join(lines))
    summary = "; ".join(f"{r['name']}={'offline' if not r['online'] else ('bad' if r['problems'] else 'good')}" for r in results)
    log(summary + "".join(f" | {r['name']} fixed: {f}" for r in results for f in r["fixed"])
        + "".join(f" | {r['name']} problem: {p}" for r in results for p in r["problems"]))
    if "--report" in sys.argv:
        print(REPORT.read_text())
    # routine-deliver.py closes this routine's ticket only on a run whose log it reads as ok, and
    # that reading needs a status line, so a clean run says which device was in which state.
    if lasting:
        print("ROUTINE-STATUS: attention Sunday has a device problem the check could not repair "
              "for 15 minutes: " + "; ".join(lasting))
    else:
        print("ROUTINE-STATUS: ok " + summary)


if __name__ == "__main__":
    main()
