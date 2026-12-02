#!/usr/bin/env python3
"""Keeps Sunday working on every device, every 3 minutes (cron, under flock).

    Pi        the voice server (voice-assistant) and the car gateway (sunday-car) are up, port
              8794 is listening, and the public /car/health the iPhone uses answers. A stopped
              service is restarted.
    Windows   Sunday.exe is running, connected to the Pi, and its app code matches develop. Not
              running: started through its "Sunday" task. Not connected two checks in a row:
              restarted. Behind develop: the changed files are packed into its app.asar (the old
              one kept as app.asar.bak-<time>) and the app is restarted.
    Mac       Sunday.app is running and its tunnel to the Pi answers. Not running: opened. Tunnel
              down two checks in a row: restarted. Behind develop: the Mac builds develop in a
              throwaway worktree, signs it with its Apple Development certificate (a stable
              signature keeps macOS's microphone permission across updates), swaps it into
              /Applications and opens it; the old app comes back if the new one won't start.
    Cube      the speaker is connected to the voice server.

A machine that is off (the Mac or the PC asleep) is reported as offline, not as broken.
Nothing is emailed. The current picture is one file, updated in place:
    ~/sunday-device-check/report.md
History: ~/routine-logs/sunday-device-check.log

What gets compared comes from develop's own popup/package.json, so it follows any reorganisation:
the app code is every file its `build.files` ships (paths relative to popup/, possibly nested like
views/home/HomeView.js), less vendor/** and host.json; the resources are the `to` names in
SHIPPED_RES, their sources read from `build.mac/win.extraResources` `from` paths. A code file the
installed app still has but develop no longer ships (an old flat app.js) is removed from the
Windows app.asar when it is repacked.

    sunday-device-check.py            check and repair everything
    sunday-device-check.py --report   check and repair, then print the report
"""
import base64
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

HOME = Path.home()
DIR = HOME / "sunday-device-check"
STATE = DIR / "state.json"
REPORT = DIR / "report.md"
LOG = HOME / "routine-logs" / "sunday-device-check.log"
REPO = HOME / "voice-src" / "Sunday"
BRANCH = "origin/develop"
# App code from build.files is compared, except these (vendor is copied in at build, host.json baked).
SKIP_CODE = ("vendor/**", "host.json")
CODE_EXT = (".js", ".html", ".css")
# Resources compared, by their shipped (`to`) names. The Mac's ear runs outside the app's code: its
# Python as shipped, and the audio helper's source, shipped beside the binary so a change is seen.
SHIPPED_RES = {"win": ["audio-playing.ps1"], "mac": ["ear/mac_ear.py", "ear/mac_presence.py", "ear-audio.swift"]}
WIN = "trentons-desktop"
MAC = "trenton-mac"
CUBE_IP = "192.0.2.37"
WIN_STAGE = "C:/Users/trent/AppData/Local/Temp/sunday-deploy"
OFFLINE = "offline (asleep or off), nothing to check"
SSH = ["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes"]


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


def ps(script, timeout=180):
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    rc, out = run(SSH + [WIN, f"powershell -NoProfile -NonInteractive -EncodedCommand {enc}"], timeout)
    lines = [l for l in out.splitlines() if not l.startswith("#< CLIXML") and not l.startswith("<Objs")]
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
    """A file of develop's popup/, or None when it isn't there."""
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


def develop():
    """(tree, app code paths, files, resources) of develop's popup/, all read from develop itself.
    files: code path -> bytes, and "res:<mac shipped name>" -> bytes; res: win shipped name -> bytes."""
    run(["git", "-C", str(REPO), "fetch", "-q", "origin", "develop"], 120)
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


# ------------------------------------------------------------------------- Pi

def check_pi():
    out = {"name": "Pi", "online": True, "problems": [], "fixed": []}
    for svc in ("voice-assistant", "sunday-car"):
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
        with urllib.request.urlopen("https://sunday.tail1f78d7.ts.net/car/health", timeout=20) as r:
            ok = json.loads(r.read()).get("ok")
        if not ok:
            out["problems"].append("/car/health (the iPhone's way in) answered but not ok")
    except Exception as e:
        out["problems"].append(f"/car/health (the iPhone's way in) did not answer: {e}")
    return out


def clients_on_8794():
    rc, st = run(["ss", "-tn", "state", "established", "( sport = :8794 )"])
    return st


# -------------------------------------------------------------------- Windows

WIN_PROBE = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ids = @((Get-Process Sunday).Id)
$conn = @(Get-NetTCPConnection -State Established | ? { $ids -contains $_.OwningProcess -and $_.RemotePort -eq 8794 })
$w = @(Get-CimInstance Win32_Process -Filter "name='powershell.exe'" | % CommandLine | Select-String -Pattern 'audio-playing' | % { $_.Matches[0].Value })
[pscustomobject]@{ running = $ids.Count; connected = $conn.Count; watchers = ($w | Sort-Object -Unique) } | ConvertTo-Json -Compress
"""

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

WIN_DEPLOY = r"""
$ErrorActionPreference = 'Stop'
$res = "$env:LOCALAPPDATA\Programs\Sunday\resources"
$stage = "$env:TEMP\sunday-deploy"
$x = "$stage\x"
if (Test-Path $x) { Remove-Item $x -Recurse -Force }
& npx.cmd -y @electron/asar extract "$res\app.asar" $x 2>$null | Out-Null
if (-not (Test-Path "$x\main.js")) { throw 'could not open the installed app.asar' }
foreach ($f in @(__APPCHANGED__)) { $d = Join-Path $x $f; New-Item -ItemType Directory -Force (Split-Path $d) | Out-Null; Copy-Item (Join-Path "$stage\app" $f) $d -Force }
foreach ($f in @(__APPGONE__)) { Remove-Item (Join-Path $x $f) -Force -ErrorAction SilentlyContinue }
Get-ChildItem $x -Recurse -Directory | Sort-Object { $_.FullName.Length } -Descending | ? { -not (Get-ChildItem $_.FullName -Force) } | Remove-Item -Force
if (Test-Path "$stage\app.asar.new") { Remove-Item "$stage\app.asar.new" -Force }
& npx.cmd -y @electron/asar pack $x "$stage\app.asar.new" 2>$null | Out-Null
if (-not (Test-Path "$stage\app.asar.new")) { throw 'packing the new app.asar failed' }
Get-Process Sunday -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2
$stamp = Get-Date -Format 'yyyyMMdd-HHmm'
Copy-Item "$res\app.asar" "$res\app.asar.bak-$stamp" -Force
Copy-Item "$stage\app.asar.new" "$res\app.asar" -Force
foreach ($f in @(__RESCHANGED__)) {
  if (Test-Path "$res\$f") { Copy-Item "$res\$f" "$res\$f.bak-$stamp" -Force }
  Copy-Item "$stage\res\$f" "$res\$f" -Force
}
Start-ScheduledTask -TaskName Sunday
Start-Sleep -Seconds 8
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
    if not probe.get("running"):
        ps("Start-ScheduledTask -TaskName Sunday; Start-Sleep -Seconds 10", 60)
        probe = last_json(ps(WIN_PROBE, 60)[1]) or {}
        if probe.get("running"):
            out["fixed"].append("Sunday wasn't running; started it")
        else:
            out["problems"].append("Sunday isn't running and would not start")
    elif not probe.get("connected"):
        if state.get("win_disconnected"):
            ps("Get-Process Sunday | Stop-Process -Force; Start-Sleep 2; Start-ScheduledTask -TaskName Sunday; Start-Sleep 12", 60)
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

    # Code: compared when develop's popup moves, and once a day regardless.
    day = now().strftime("%Y-%m-%d")
    if tree and (state.get("win_tree") != tree or state.get("win_day") != day):
        script = WIN_HASHES.replace("__FILES__", ps_list(app)).replace("__RES__", ps_list(SHIPPED_RES["win"]))
        have = last_json(ps(script, 240)[1])
        if have is None:
            out["problems"].append("couldn't read the installed app's code to compare it with develop")
        else:
            app_changed = [n for n in app if files.get(n) is not None and have.get(n) != sha(files[n])]
            res_changed = [n for n in SHIPPED_RES["win"] if res.get(n) is not None and have.get("res:" + n) != sha(res[n])]
            installed = have.get("__installed__") or []
            if isinstance(installed, str):
                installed = [installed]
            # Code develop no longer ships (an old flat app.js after a move) leaves the asar.
            app_gone = sorted(n for n in installed if n.endswith(CODE_EXT) and n not in app
                              and not n.startswith(("vendor/", "node_modules/")))
            if app_changed or res_changed or app_gone:
                what = ", ".join(app_changed + res_changed + ["-" + n for n in app_gone])
                ok, msg = deploy_windows(files, res, app_changed, res_changed, app_gone)
                if ok:
                    out["fixed"].append("updated the app to develop (" + what + ") and restarted it; " + msg)
                    state["win_tree"], state["win_day"] = tree, day
                else:
                    out["problems"].append("app is behind develop (" + what + ") and the update failed: " + msg)
            else:
                state["win_tree"], state["win_day"] = tree, day
    out["code"] = "matches develop" if state.get("win_tree") == tree else "not confirmed"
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
    script = (WIN_DEPLOY.replace("__APPCHANGED__", ps_list(app_changed)).replace("__APPGONE__", ps_list(app_gone))
              .replace("__RESCHANGED__", ps_list(res_changed)))
    rc, txt = ps(script, 400)
    res_json = last_json(txt)
    if not res_json or not res_json.get("ok"):
        return False, txt.strip()[-300:]
    log(f"windows deploy: {app_changed + res_changed} removed {app_gone} backup {res_json.get('backup')}")
    return True, f"backup {res_json.get('backup')}"


# ------------------------------------------------------------------------ Mac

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
    if not p.get("running"):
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
            out["problems"].append("couldn't read the Mac app's code to compare it with develop")
        else:
            behind = [n.removeprefix("res:") for n in want if files.get(n) is not None and have.get(n) != sha(files[n])]
            if behind:
                ok, msg = deploy_mac()
                if ok:
                    out["fixed"].append("Mac app was behind develop (" + ", ".join(behind) + "); " + msg)
                    state["mac_popup"], state["mac_day"] = tree, day
                else:
                    out["problems"].append("Mac app is behind develop (" + ", ".join(behind) + ") and the update failed: " + msg)
            else:
                state["mac_popup"], state["mac_day"] = tree, day
    out["code"] = "matches develop" if state.get("mac_popup") == tree else "not confirmed"
    return out


MAC_DEPLOY = r"""
set -euo pipefail
export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
R=$HOME/Development/GitHub/AI/Sunday
git -C "$R" fetch -q origin develop
T=$(mktemp -d /tmp/sunday-mac.XXXXXX); W=$T/w
trap 'git -C "$R" worktree remove --force "$W" 2>/dev/null; rm -rf "$T"' EXIT
git -C "$R" worktree add -q --detach "$W" origin/develop
cat > "$T/build.sh" <<'B'
set -e
W=$1; R=$2
cd "$W/popup"
if cmp -s package-lock.json "$R/popup/package-lock.json" && [ -d "$R/popup/node_modules" ]; then
  ln -s "$R/popup/node_modules" node_modules
else
  npm ci --no-audit --no-fund >/dev/null 2>&1
fi
npm run -s dist:mac >/dev/null 2>&1
APP=$(ls -d dist/mac*/Sunday.app | head -1)
# Never ad hoc: an ad hoc signature is new on every build, and macOS asks for the microphone and
# the system audio again after each one. No certificate, no update.
ID=$(security find-identity -v -p codesigning | awk -F'"' '/Apple Development/ {print $2; exit}')
[ -n "$ID" ] || { echo "no Apple Development certificate in the keychain"; exit 1; }
codesign --force --deep --sign "$ID" "$APP"
codesign -d -r- "$APP" 2>&1 | grep -q 'certificate leaf' || { echo "the build's signature isn't the certificate's"; exit 1; }
osascript -e 'quit app "Sunday"' >/dev/null 2>&1 || true
sleep 3; pkill -x Sunday || true; sleep 1
rm -rf /Applications/Sunday.app.previous
mv /Applications/Sunday.app /Applications/Sunday.app.previous
ditto "$APP" /Applications/Sunday.app
open -a /Applications/Sunday.app; sleep 10
if pgrep -qx Sunday; then
  rm -rf /Applications/Sunday.app.previous; echo deployed=1
else
  rm -rf /Applications/Sunday.app; mv /Applications/Sunday.app.previous /Applications/Sunday.app
  open -a /Applications/Sunday.app; echo deployed=0; exit 1
fi
B
cd "$W/clients/ios" && scripts/gui-run.sh zsh "$T/build.sh" "$W" "$R"
"""


def deploy_mac():
    """(ok, what happened): develop's Mac app built, signed and put in /Applications on the Mac."""
    rc, txt = run(SSH + [MAC, "zsh -s"], 1200, inp=MAC_DEPLOY)
    if "deployed=1" in txt:
        log("mac deploy: develop's app installed")
        return True, "updated the app to develop and restarted it"
    return False, (txt.strip()[-300:] or f"exit {rc}")


# ----------------------------------------------------------------------- Cube

def check_cube(conns):
    out = {"name": "Cube (speaker)", "online": True, "problems": [], "fixed": []}
    if f"{CUBE_IP}:" not in conns:
        out["problems"].append("the speaker isn't connected to the voice server")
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
    tree, app, files, res = develop()
    results = [check_pi()]
    results.append(check_windows(state, tree, app, files, res))
    results.append(check_mac(state, tree, app, files))
    results.append(check_cube(clients_on_8794()))
    STATE.write_text(json.dumps(state, indent=1))

    stamp = now().strftime("%b %-d, %Y %-I:%M %p CT")
    lines = ["# Sunday on every device", "", f"Last check: {stamp} (every 3 minutes; develop popup {(tree or '?')[:7]})", ""]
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


if __name__ == "__main__":
    main()
