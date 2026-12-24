"""Checks and repairs Sunday on the Windows PC, and keeps its app on main."""
import base64
import html
import re

from services.device_checks.CheckCommandService import DIR, OFFLINE, SSH, WIN, last_json, log, now, run
from services.device_checks.DeviceToolsService import device_tools
from services.device_checks.PopupReleaseService import CODE_EXT, SHIPPED_RES, sha

WIN_STAGE = "C:/Users/trent/AppData/Local/Temp/sunday-deploy"
SIGNED_OUT = "nobody is signed in, so there is no desktop to run Sunday on; it starts at sign-in"
# cmd.exe on the PC refuses a line of about 8,170 characters.
WIN_COMMAND_MAX = 8000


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
