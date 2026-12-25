"""Checks and repairs Sunday on the Mac, and keeps its app and its checkout on main."""
from services.device_checks.CheckCommandService import MAC, OFFLINE, SSH, last_json, log, now, run
from services.device_checks.DeviceToolsService import READ_TOOLS, device_tools
from services.device_checks.PopupReleaseService import BRANCH, REPO, SHIPPED_RES, sha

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


# The app deploy builds from a worktree of this checkout. Fast-forward a clean main only; another
# branch or local edits are only reported.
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
cd "$W/popup"
# The checkout's modules only when they hold the build tool: an emptied folder still exists.
if cmp -s package-lock.json "$R/popup/package-lock.json" && [ -x "$R/popup/node_modules/.bin/electron-builder" ]; then
  ln -s "$R/popup/node_modules" node_modules
else
  npm ci --no-audit --no-fund >/dev/null 2>&1
fi
# The build signs itself (popup/services/builds/MacSignService.js), on the Mac mini when this Mac has
# no usable certificate.
npm run -s dist:mac >"$W/../build.log" 2>&1 || { tail -5 "$W/../build.log"; exit 1; }
APP=$(ls -d dist/mac*/Sunday.app | head -1)
codesign --verify --deep --strict "$APP" || { echo "the build's signature does not verify"; exit 1; }
codesign -d -r- "$APP" 2>&1 | grep -q 'certificate leaf' || { echo "the build's signature isn't the certificate's"; exit 1; }
osascript -e 'quit app "Sunday"' >/dev/null 2>&1 || true
sleep 3; pkill -x Sunday || true; sleep 1
rm -rf /Applications/Sunday.app.previous
[ ! -e /Applications/Sunday.app ] || mv /Applications/Sunday.app /Applications/Sunday.app.previous
ditto "$APP" /Applications/Sunday.app
# macOS shows the icon of any copy with this name, and its menus keep the one they first drew.
LS=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
mdfind 'kMDItemCFBundleIdentifier == "com.taylorurl.sunday-popup"' | { grep "^$R/popup/dist/" || true; } |
  while read -r OLD; do "$LS" -u "$OLD" || true; done
rm -rf "$R/popup/dist"
"$LS" -f /Applications/Sunday.app || true
if ! cmp -s /Applications/Sunday.app/Contents/Resources/Assets.car \
    /Applications/Sunday.app.previous/Contents/Resources/Assets.car; then
  killall ControlCenter NotificationCenter 2>/dev/null || true
fi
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
