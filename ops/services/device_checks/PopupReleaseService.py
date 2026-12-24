"""What main's desktop app ships, read from main itself in the Pi's checkout. The file list comes from
main's popup/package.json `build.files`, so it follows any reorganization."""
import hashlib
import json
import re
import subprocess

from services.device_checks.CheckCommandService import HOME, run

REPO = HOME / "voice-src" / "Sunday"
BRANCH = "origin/main"
# voice-autodeploy.sh fetches this checkout every minute; two fetches at once make git refuse the
# ref update ("cannot lock ref"), so both wait on this lock.
FETCH_LOCK = HOME / "routine-logs" / "sunday-src-fetch.lock"
# App code from build.files is compared, except host.json, which is baked in at build.
SKIP_CODE = ("host.json",)
CODE_EXT = (".js", ".html", ".css", ".woff2")
# Resources compared, by their shipped (`to`) names. The Mac's ear runs outside the app's code: its
# Python as shipped (the scripts, and the modules mac_ear.py imports), and the audio helper's source, shipped beside the binary so a change is seen.
# The Mac's icon is compiled into the app, so its sources are shipped beside it for the same reason.
SHIPPED_RES = {"win": ["audio-playing.ps1", "icon.ico"], "mac": [
    "icon.icon/icon.json", "icon.icon/Assets/sun.svg", "icon.icon/Assets/glass.svg",
    "ear/mac_ear.py", "ear/mac_presence.py", "ear-audio.swift", "ear/constants/ears/EarConfig.py",
    *(f"ear/services/ears/{n}.py" for n in ("EarDingService", "EarHelperService", "EarLevelService", "EarLogService",
                                            "EarSpeakerService", "EarWakeWordService"))]}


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
