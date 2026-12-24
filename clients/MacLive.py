#!/usr/bin/env python3
"""The Mac's share of Sunday's live picture (server/services/pictures/LivePictureService.py), pushed to the Pi every minute by a
LaunchAgent as DATA/live-mac.json:

  calendar  the next day and a half of events, and at least to the end of tomorrow, read from
            the Calendar store iCloud syncs into (Calendar.sqlitedb), whose occurrence cache
            already has repeating events laid out. Suggested events ("Found in Mail") and
            declined or cancelled ones are left out. Nothing launches Calendar.
  mail      unread mail in Apple Mail's inboxes (its Envelope Index): how many, and the newest
            five by sender and subject. The owner's Outlook mail is in no store this can read, so
            the picture says it is left out ("not_read").
  presence  the app in front (lsappinfo), how long since he last typed or pointed, whether the
            screen is locked, and whether the Mac is on the home network (null when the profile
            names no home). The idle time and home come from popup/services/presences/MacPresenceService.py, which the
            Mac ear uses too.

The calendar and mail are read on the Mac mini, which is always on, by way of the Pi
(ssh sunday "ssh trenton-mini MacLive.py read"). Both stores need Full Disk Access, which the mini's
ssh server has. When this Mac is asleep and pushes nothing, the Pi asks the mini the same thing itself,
so the calendar and mail stay current without it.

The hop's first leg is the Tailscale SOCKS proxy, and it is slow as well as lossy: three to
twenty-five seconds a time, with a drop every few minutes. So a push sends the calendar and mail
the run before it read, and reads again once it has landed, for the run after. Both legs out of
this Mac share one ssh connection to the Pi (to_pi), because what drops them is the proxy's dial
rather than the route, and a connection made before a burst of those carries right through it. Presence is read
here in a second and is always this minute's; calendar and mail are a minute behind, which is
nothing against the ten minutes LivePictureService.py says either as current for. A minute whose
read failed keeps what it last read rather than pushing a picture with neither section in it. Each
section keeps the "at" it was read at, which is what tells the reader how old it is, and the
sections kept are named under "carried". A reading over ten minutes old is not kept: by then
LivePictureService.py would not say it as current anyway, and a store that really can't be read
belongs in "errors" under its own name, where the routine watchdog on the Pi reports it.

The push writes <path>.tmp on the Pi and moves it over <path>, so the Pi never reads half a file.
When the Pi can't be reached the run ends quietly; LivePictureService.py stops trusting a push ten minutes old.

    MacLive.py [push] [--dest PATH]    collect and push (what the LaunchAgent runs)
    MacLive.py print                   collect and print the JSON; push nothing
    MacLive.py read                    calendar and mail only, read here, as JSON
    MacLive.py install [--dest PATH]   write ~/Library/LaunchAgents/com.sunday.live.plist, load it
    MacLive.py uninstall               unload it and remove the plist
    MacLive.py status                  whether it is loaded, and how its last run went

--dest is the file on the Pi, relative to its home unless absolute; the default is
voice-assistant/data/live-mac.json. This runs on the python that ships with macOS (3.9), so
it keeps to the standard library and to what that python can parse.
"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent / "mac"), str(HERE.parent.parent / "popup")]
from services.live.LaunchAgentService import install, status, uninstall  # noqa: E402
from services.live.LivePushService import collect, run_push  # noqa: E402
from services.live.StoreReadService import read_here  # noqa: E402


def main(argv) -> int:
    args = list(argv)
    dest = None
    if "--dest" in args:
        i = args.index("--dest")
        if i + 1 >= len(args):
            print("--dest needs a path", file=sys.stderr)
            return 64
        dest = args[i + 1]
        del args[i:i + 2]
    verb = args[0] if args else "push"
    if verb == "push":
        return run_push(dest)
    if verb == "print":
        print(json.dumps(collect(), indent=1, ensure_ascii=False))
        return 0
    if verb == "read":
        print(json.dumps(read_here(time.time()), separators=(",", ":"), ensure_ascii=False))
        return 0
    if verb == "install":
        return install(HERE, dest)
    if verb == "uninstall":
        return uninstall()
    if verb == "status":
        return status()
    print(__doc__.strip().split("\n\n")[-2], file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
