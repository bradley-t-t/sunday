#!/usr/bin/env python3
"""Who is home, and the thermostats set by it. The device check runs this every 3 minutes:

    PresenceService.py tick          read when a reading is due, decide, and set the thermostats
    PresenceService.py tick --dry    the same, but only say what it would set and keep nothing
    PresenceService.py where         read now and say who is home

FindMy on the Mac mini shows the phones: the owner's in Devices, and in People the ones shared with the owner.
FindMyReaderService.swift pictures and reads its window there. A list row says "Home" or a town and how old that is; how far away a
phone is comes from its pin, on a map measured from the towns named on it, or on the Devices map zoomed out
when the close one names too few.

The house is `here` when anyone is home, `coming` when nobody is but someone is getting closer, and
`gone` when everyone has been away for GONE_AFTER. The thermostats are set when that changes and then left
alone, so a temperature someone sets by hand stands until the next change, or until the thermostat's time
in `daily`, when it is set again if anyone is home or on the way. A temperature asked of Sunday stands
through that day's time in `daily`: DeviceService.py keeps when each thermostat was last asked in
state/asked.json. A phone that can't be placed
changes nothing, and after LOST_AFTER of that the house is taken as `here`. A phone with a town and no pin
is measured by the town's own center: well outside home it is `away` like any other. Nearer, or in a town
the geocoder doesn't know, it is `unknown`: it may be on its way, so the house is never taken as `gone`
while one is; it is `coming` for LOST_AFTER, then `here`, and the check raises it. A phone
that read home stays home until a reading puts it clearly outside home, so a late reading errs toward
whoever is in the house. When presence.json has an `address`, the saved home point must lie within
HOME_MILES of it, or no thermostat is set.

Who and what is in ~/.config/owner/presence.json on the Pi (.agents/Devices.md). Positions are used and
dropped: state/presence.json keeps each phone's distance from home for the last half hour and nothing older.
Prints one JSON line; `problems` are the sentences the device check raises.
"""

import hashlib
import json
import math
import re
import subprocess
import sys
import time
from itertools import permutations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.connections.ConnectionService import ssh  # noqa: E402
from services.discoveries.DiscoveryService import neighbours  # noqa: E402
from services.thermostats.SensiService import SensiService  # noqa: E402
from utils.devices.DeviceUtility import REGISTRY, STATE, DeviceError, last_json, log, read_json, write_json  # noqa: E402

READER = Path(__file__).with_name("FindMyReaderService.swift")
SETTINGS = REGISTRY.with_name("presence.json")
OWNER = REGISTRY.with_name("owner.json")
KEPT = STATE / "presence.json"
ASKED = STATE / "asked.json"
TOWNS = STATE / "towns.json"
HOST = "trenton-mini"

MINUTE = 60
# Each reading makes the phones report where they are, so a house with someone in it is read less often.
EVERY_HERE, EVERY_AWAY = 9 * MINUTE, 3 * MINUTE
STALE = 25 * MINUTE        # an older place says nothing about now
GONE_AFTER = 10 * MINUTE
LOST_AFTER = 60 * MINUTE
UNSEEN_AFTER = 24 * 60 * MINUTE  # a phone unplaced this long is raised even when nothing depended on it
STOPPED = 25 * MINUTE      # no nearer for this long is not on the way
HOME_MILES = 0.3
CLEARLY_OUT = 2 * HOME_MILES  # miles, beyond the reading's own error, that end a phone being home
CLOSER, FARTHER = 1.0, 1.0  # miles that make a trip home, and that end one
FAR = 40                    # miles; beyond this nobody is nearly home
TOWN_OFF = 5                # miles a phone may be from the center of the town its row names

# Compiles the reader when this version of it isn't there yet, then runs it.
REMOTE = """d=$HOME/Library/Caches/sunday; b=$d/find-my-{version}
[ -x "$b" ] || {{ mkdir -p "$d"; rm -f "$d"/find-my-*; cat > "$d/find-my.swift"
swiftc -O -suppress-warnings -o "$b.new" "$d/find-my.swift" >&2 && mv "$b.new" "$b"; }} || exit 3
exec "$b" {args} < /dev/null"""


class Unread(Exception):
    """The Find My window couldn't be read this time."""


def reader(*args) -> dict:
    code = READER.read_text()
    quoted = " ".join("'" + str(a).replace("'", "") + "'" for a in args)
    script = REMOTE.format(version=hashlib.sha256(code.encode()).hexdigest()[:12], args=quoted)
    status, out = ssh(HOST, script, 150, code)
    answer = last_json(out)
    if answer is None:
        raise Unread("the Mac mini isn't answering" if status == 255 else f"the Find My reader failed: {out[-200:]}")
    if answer.get("error"):
        raise Unread(answer["error"])
    return answer


def flat(lat: float, lon: float) -> tuple[float, float]:
    """Mercator degrees, east and south, which a map's pixels are proportional to."""
    return lon, -math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def town_names(tab: dict) -> list[tuple[str, dict]]:
    out = []
    for t in tab["texts"]:
        name = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", t["text"])
        name = re.sub(r"^o(?=[A-Z])", "", name)     # the town's dot, read as a letter
        if t["x"] > 325 and re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][a-z]+)*", name):
            out.append((name, t))
    return out


def town_places(names: set[str], home: tuple[float, float], state: str) -> dict:
    """Where each named town is, asked of Apple's geocoder once and kept."""
    known = read_json(TOWNS, {}) or {}
    new = sorted(n for n in names if n not in known)[:20]
    if new:
        found = reader("places", *home, *(f"{n}, {state}" for n in new))
        known.update({n: found.get(f"{n}, {state}") for n in new})
        write_json(TOWNS, dict(list(known.items())[-400:]))
    return {n: known[n] for n in names if known.get(n)}


def measure(tab: dict, home: tuple[float, float], places: dict):
    """The map's scale and offset as (pixels per degree, x0, y0), from the towns named on it and the house
    marker, or None. Labels sit to either side of their dot and some names are another town's, so the
    answer is the one most labels agree on."""
    points = []
    for name, t in town_names(tab):
        if name in places:
            points.append((*flat(*places[name]), (t["x"] + 3, t["x"] + t["w"] - 3), t["y"] + t["h"] / 2))
    for m in tab["marks"]:
        if m["kind"] == "house":
            points.append((*flat(*home), (m["x"] + m["w"] / 2,) * 2, m["y"] + m["h"] / 2))
    best = []
    for a, b in permutations(points, 2):
        if b[0] - a[0] < 0.02:
            continue
        for ax in set(a[2]):
            for bx in set(b[2]):
                scale = (bx - ax) / (b[0] - a[0])
                if scale <= 0:
                    continue
                x0, y0 = ax - scale * a[0], a[3] - scale * a[1]
                agree = []
                for p in points:
                    x = min(p[2], key=lambda v: abs(v - x0 - scale * p[0]))
                    if abs(x - x0 - scale * p[0]) < 9 and abs(p[3] - y0 - scale * p[1]) < 9:
                        agree.append((p[0], p[1], x, p[3]))
                if len(agree) > len(best):
                    best = agree
    if len(best) < 4:
        return None
    n = len(best)
    mx, my, mu, mv = (sum(p[i] for p in best) / n for i in range(4))
    scale = (sum((p[0] - mx) * (p[2] - mu) + (p[1] - my) * (p[3] - mv) for p in best)
             / sum((p[0] - mx) ** 2 + (p[1] - my) ** 2 for p in best))
    return scale, mu - scale * mx, mv - scale * my


def miles_from_home(x: float, y: float, home: tuple[float, float], scale) -> tuple[float, float]:
    """How far the pixel is from home, and how far off that may be."""
    per_pixel = 69.17 * math.cos(math.radians(home[0])) / scale[0]
    hx, hy = flat(*home)
    return math.hypot(x - scale[1] - scale[0] * hx, y - scale[2] - scale[0] * hy) * per_pixel, 3 * per_pixel


def age(text: str) -> float | None:
    """How old a row's place is, in seconds, from "Home • 3 min. ago"."""
    if re.search(r"\b(Now|Live)\b", text):
        return 0
    m = re.search(r"(\d+)\s*(min|hr|hour|day)", text)
    return int(m[1]) * {"min": 60, "hr": 3600, "hour": 3600, "day": 86400}[m[2]] if m else None


def row(tab: dict, name: str) -> tuple[dict, str] | None:
    """A person's or device's row: its title, and the line under it."""
    plain = lambda s: re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()
    listed = [t for t in tab["texts"] if 40 < t["x"] < 310]
    for t in listed:
        if plain(t["text"]) == plain(name):
            under = [u for u in listed if 8 < u["y"] - t["y"] < 32 and abs(u["x"] - t["x"]) < 12]
            return t, min(under, key=lambda u: u["y"])["text"] if under else ""
    return None


def pin(tab: dict, person: dict, title: dict, home, scale) -> tuple[float, float] | None:
    """Where the person's pin is on the map."""
    if person["list"] == "people":      # a round picture with the initials the row's own picture has
        initials = [t for t in tab["texts"] if t["x"] < 40 and abs(t["y"] - title["y"]) < 20]
        on_map = [t for t in tab["texts"] if t["x"] > 325 and initials and t["text"] == initials[0]["text"]]
        if len(on_map) == 1:
            return on_map[0]["x"] + on_map[0]["w"] / 2, on_map[0]["y"] + on_map[0]["h"] / 2
        return None
    away = []                           # a device's bubble; the ones at home are the computers'
    for m in tab["marks"]:
        if m["kind"] == "bubble" and m["w"] > 30 and m["h"] > 30:
            at = m["x"] + m["w"] / 2, m["y"] + m["h"]
            if scale and miles_from_home(*at, home, scale)[0] > max(HOME_MILES, 60 * 69 / scale[0]):
                away.append(at)
    return away[0] if len(away) == 1 else None


def reading(person: dict, seen: dict, home, state: str, now: float, home_town: str | None) -> dict:
    """One phone now: place (home, away, unknown when it is away with no distance, or None when it can't be
    told), miles, off, seen and town."""
    tab = seen[person["list"]]
    found = row(tab, person["row"])
    if not found:
        return {"place": None, "why": f"{person['name']} isn't in Find My's list"}
    title, line = found
    old = age(line)
    town = re.split(r"\s*[•·\-–]\s*", line)[0].strip()
    if old is None or old > STALE:
        return {"place": None, "why": f"{person['name']}'s phone last said where it is too long ago"}
    out = {"seen": now - old, "town": town}
    if town == "Home":
        return {**out, "place": "home", "miles": 0.0}
    scale = measure(tab, home, town_places({n for n, _ in town_names(tab)}, home, state))
    at = pin(tab, person, title, home, scale)
    wide = seen.get(f"{person['list']}_wide")
    if not (scale and at) and wide:     # the close map names too few towns to measure; the wide one names more
        scale = measure(wide, home, town_places({n for n, _ in town_names(wide)}, home, state))
        at = pin(wide, person, title, home, scale)
    if scale and at:
        miles, off = miles_from_home(*at, home, scale)
        return {**out, "place": "home" if miles <= HOME_MILES + off else "away", "miles": round(miles, 2), "off": round(off, 2)}
    if person["list"] == "devices":     # Devices says Home by name, so any town is not home
        return by_town(out, town, home, state)
    houses = [m for m in tab["marks"] if m["kind"] == "house"]
    if at and houses and math.hypot(at[0] - houses[0]["x"], at[1] - houses[0]["y"]) < 60:
        return {**out, "place": "home", "miles": 0.0}
    if home_town and town != home_town:
        return by_town(out, town, home, state)
    return {**out, "place": None, "why": f"{person['name']}'s pin can't be measured on the map"}


def by_town(out: dict, town: str, home: tuple[float, float], state: str) -> dict:
    """A phone away with no pin, placed by its town's center: away when that is clearly outside home, else
    unknown."""
    place = town_places({town}, home, state).get(town)
    if not place:
        return {**out, "place": "unknown", "miles": None}
    lat1, lon1, lat2, lon2 = map(math.radians, (*home, *place))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    miles = round(2 * 3958.8 * math.asin(math.sqrt(a)), 2)
    if miles - TOWN_OFF > CLEARLY_OUT:
        return {**out, "place": "away", "miles": miles, "off": TOWN_OFF}
    return {**out, "place": "unknown", "miles": None}


def on_wifi(mac: str) -> bool:
    """The phone with this hardware address answers on the house network."""
    ip = neighbours().get(mac.lower())
    return bool(ip) and subprocess.run(["ping", "-c", "3", "-W", "1", ip], capture_output=True).returncode == 0


def approaching(kept: dict, now: float) -> bool:
    """Whether a phone that is away is on its way home, from its distances over the last half hour."""
    trail = [(t, m) for t, m in kept.get("trail", []) if now - t <= 30 * MINUTE]
    if len(trail) < 2 or trail[-1][1] > FAR:
        return False
    last = trail[-1][1]
    nearest_before = min(m for _, m in trail[:-1])
    if last > nearest_before + FARTHER:
        return False
    need = max(CLOSER, 2 * kept.get("off", 0))
    farthest_at, farthest = max(trail[:-1], key=lambda p: p[1])
    moved = [t for (t, m), (_, before) in zip(trail[1:], trail) if before - m >= 0.3]
    return farthest - last >= need and bool(moved) and now - moved[-1] < STOPPED and farthest_at < trail[-1][0]


def decide(kept: dict, now: float) -> str:
    """The house's state from what each phone last said, keeping the one it is in when that can't be told."""
    people = kept["people"].values()
    placed = [p for p in people if p.get("place") in ("home", "away") and now - p.get("seen", 0) <= STALE]
    unknown = [p for p in people if p.get("place") == "unknown" and now - p.get("seen", 0) <= STALE]
    house = kept.get("house")
    if any(p.get("place") == "home" for p in people):   # home holds until a reading clearly says otherwise
        kept.pop("lost", None)
        kept.pop("empty", None)
        return "here"
    if any(approaching(p, now) for p in placed):
        kept.pop("lost", None)
        return "coming"
    if unknown:                         # away with no distance may be on the way, never empty, for an hour
        kept.pop("empty", None)
        kept.setdefault("lost", now)
        return "here" if house == "here" or now - kept["lost"] >= LOST_AFTER else "coming"
    if len(placed) < len(kept["people"]):
        kept.setdefault("lost", now)
        return "here" if now - kept["lost"] >= LOST_AFTER else house or "here"
    kept.pop("lost", None)
    kept.setdefault("empty", now)
    return "gone" if now - kept["empty"] >= GONE_AFTER else house or "here"


def note(kept: dict, person: dict, r: dict, now: float) -> None:
    p = kept["people"].setdefault(person["id"], {})
    p["why"] = r.get("why")
    if not r["place"]:
        return
    if p.get("place") == "home" and r["place"] != "home" and not clearly_out(r):
        p["held"] = f"read {r['place']}" + (f" at {r['miles']} miles" if r.get("miles") is not None else "")
        return
    p.pop("held", None)
    trail = [e for e in p.get("trail", []) if now - e[0] <= 30 * MINUTE]
    if r["place"] == "away" and r.get("miles") is not None and (not trail or r["seen"] > trail[-1][0] + 30):
        trail.append([round(r["seen"]), r["miles"]])
    p.update(place=r["place"], seen=r["seen"], off=r.get("off", 0), trail=[] if r["place"] == "home" else trail)
    if r["place"] == "home" and r["town"] != "Home":
        p["home_town"] = r["town"]


def clearly_out(r: dict) -> bool:
    """A reading that puts the phone outside home beyond what the reading itself may be off by."""
    return r["place"] == "away" and r.get("miles") is not None and r["miles"] - r.get("off", 0) > CLEARLY_OUT


def home_point_wrong(settings: dict, kept: dict) -> str | None:
    """Why the saved home point can't be trusted: over HOME_MILES from the street address in presence.json.
    The address is placed by Apple's geocoder once and kept."""
    address = settings.get("address")
    if not address:
        return None
    home = read_json(OWNER, {})["home"]
    at = float(home["lat"]), float(home["lon"])
    placed = kept.get("address") or {}
    if placed.get("text") != address or not placed.get("at"):
        try:
            found = reader("address", *at, address).get(address)
        except Unread as e:
            return f"the street address in presence.json couldn't be placed: {e}"
        if not found:
            return "the street address in presence.json couldn't be placed"
        kept["address"] = placed = {"text": address, "at": [float(found[0]), float(found[1])]}
    lat, lon = placed["at"]
    miles = 69.17 * math.hypot(lat - at[0], (lon - at[1]) * math.cos(math.radians(at[0])))
    if miles > HOME_MILES:
        return f"the saved home point is {miles:.1f} miles from the street address in presence.json"
    return None


def look(settings: dict, kept: dict, now: float) -> None:
    """Reads every phone into kept."""
    home = read_json(OWNER, {})["home"]
    at = float(home["lat"]), float(home["lon"])
    try:
        seen, failed = reader("read"), None
    except Unread as e:
        seen, failed = None, str(e)
    for person in settings["people"]:
        before = kept["people"].get(person["id"], {})
        r = {"place": None, "why": failed}
        if seen:
            try:
                r = reading(person, seen, at, settings["state"], now, before.get("home_town"))
            except Unread as e:
                r = {"place": None, "why": str(e)}
        # The house's own network is the second witness, for a phone FindMy can't place.
        if not r["place"] and person.get("mac") and on_wifi(person["mac"]):
            r = {"place": "home", "seen": now, "town": "Home"}
        note(kept, person, r, now)
        if r["place"]:
            kept["placed"] = now
    kept["read"] = now


def due_today(settings: dict, kept: dict, now: float) -> list[str]:
    """The thermostats whose time in `daily` has come since they were last set, unless the house is empty or
    someone asked that thermostat for a temperature today."""
    if kept["house"] == "gone":
        return []
    today = time.strftime("%Y-%m-%d ", time.localtime(now))
    midnight = time.mktime(time.strptime(today + "00:00", "%Y-%m-%d %H:%M"))
    asked = read_json(ASKED, {}) or {}
    times = {n: time.mktime(time.strptime(today + at, "%Y-%m-%d %H:%M")) for n, at in settings.get("daily", {}).items()}
    return [n for n, at in times.items() if kept.get("set_at", {}).get(n, 0) < at <= now and asked.get(n, 0) < midnight]


def apply(settings: dict, kept: dict, names: list[str], now: float, dry: bool = False) -> list[str]:
    """Sets the named thermostats to what the house's state calls for. Returns what went wrong."""
    house = kept["house"]
    devices = {d["id"]: d for d in (read_json(REGISTRY, {}) or {}).get("devices", [])}
    wrong = []
    for name in names:
        heat, cool = settings["thermostats"][name][house]
        if dry:
            continue
        try:
            out = SensiService(devices[name]).hold(heat, cool)
            kept.setdefault("set_at", {})[name] = now
            log(f"{name} set for {house}: {out['say']}")
        except (DeviceError, KeyError) as e:
            wrong.append(f"{name} could not be set for {house}: {e}")
    return wrong


def tick(dry: bool = False, force: bool = False) -> dict:
    settings = read_json(SETTINGS)
    if not settings:
        return {"say": "No presence settings, so the thermostats aren't set by who is home.", "problems": []}
    now = time.time()
    kept = read_json(KEPT, {}) or {}
    kept.setdefault("people", {})
    wait = EVERY_HERE if kept.get("house") == "here" else EVERY_AWAY
    problems = []
    wrong_home = home_point_wrong(settings, kept)
    if wrong_home:
        if not dry:
            write_json(KEPT, kept)
        return {"house": kept.get("house"), "say": "The thermostats aren't being set: the saved home point "
                "doesn't match the house's address.", "problems": [f"{wrong_home}, so no thermostat is set"]}
    if force or now - kept.get("read", 0) >= wait - 30:
        look(settings, kept, now)
        house = decide(kept, now)
        if house != kept.get("house"):
            log(f"house: {kept.get('house')} -> {house}")
            kept.update(house=house, since=now)
            kept.pop("set", None)
    owed = [] if kept.get("set") == kept["house"] else [
        n for n in settings["thermostats"] if kept.get("set_at", {}).get(n, 0) < kept.get("since", now)]
    names = owed + [n for n in due_today(settings, kept, now) if n not in owed]
    wrong = apply(settings, kept, names, now, dry)
    if not wrong:
        kept["set"] = kept["house"]
    problems += wrong
    # A phone held at home keeps the house's state, so it is the age of the last reading that places anyone
    # which says who is home can't be told.
    unplaced = now - kept.setdefault("placed", now) >= LOST_AFTER
    if unplaced or (kept.get("lost") and now - kept["lost"] >= LOST_AFTER):
        why = "; ".join(p["why"] for p in kept["people"].values() if p.get("why"))
        problems.append(f"who is home can't be told, so the thermostats are set as if someone is: {why}")
    for person in settings["people"]:
        seen = kept["people"].get(person["id"], {}).setdefault("seen", now)
        if now - seen >= UNSEEN_AFTER:
            problems.append(f"{person['name']}'s phone hasn't been placed for a day: "
                            f"{kept['people'][person['id']].get('why') or 'no reading'}")
    if not dry:
        write_json(KEPT, kept)
    said = {"here": "Someone is home", "coming": "Someone is on the way home", "gone": "Nobody is home"}[kept["house"]]
    who = {k: {f: v.get(f) for f in ("place", "why", "held")} | {"miles": v["trail"][-1][1] if v.get("trail") else None}
           for k, v in kept["people"].items()}
    return {"house": kept["house"], "since": kept.get("since"), "people": who,
            "targets": {n: t[kept["house"]] for n, t in settings["thermostats"].items()},
            "say": f"{said}.", "problems": problems}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("tick", "where"):
        print(__doc__.strip())
        sys.exit(2)
    print(json.dumps(tick(dry=sys.argv[1] == "where" or "--dry" in sys.argv, force=sys.argv[1] == "where")))
