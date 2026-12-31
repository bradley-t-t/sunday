"""What the house is, decided from what each phone last read: `here`, `coming` or `gone`.

A distance is only as good as its source: one measured from a pin is off by a fraction of a mile, one taken
from the centre of a town by miles. Each is kept with its own error, and a phone counts as nearer or farther
only by what is left once both errors are taken off. So a town's centre and a pin a few miles from it, read in
turn from a phone that is standing still, say nothing.

A trip home starts when, after the farthest reading of the last half hour, two readings in a row of time are
each nearer than the one before, together by CLOSER, and none in between went back. One odd reading never starts
one. It then holds until the phone is home, until it is clearly FARTHER again, or until it has come no nearer
for STOPPED. The house leaves `coming` for `gone` only after a full GONE_AFTER of everyone away.
"""

import json
from pathlib import Path

MINUTE = 60
STALE = 25 * MINUTE        # an older place says nothing about now
GONE_AFTER = 10 * MINUTE
LOST_AFTER = 60 * MINUTE
TRAIL = 30 * MINUTE        # how far back distances are kept and compared
STOPPED = 25 * MINUTE      # no nearer for this long is not on the way
HOME_MILES = 0.3
CLEARLY_OUT = 2 * HOME_MILES  # miles, beyond the reading's own error, that end a phone being home
CLOSER, FARTHER = 1.0, 1.0  # miles, beyond both readings' errors, that make a trip home, and that end one
FAR = 40                    # miles; beyond this nobody is nearly home
KEEP_READINGS = 4000        # looks kept for a replay, over a week of them


def nearer(before: list, after: list) -> float:
    """How many miles nearer home the second [time, miles, off] is for certain: negative when that can't be told."""
    return before[1] - after[1] - before[2] - after[2]


def starts_trip(trail: list) -> bool:
    """Whether the last reading of a trail shows the phone on its way home."""
    last = trail[-1]
    if last[1] > FAR:
        return False
    for i, start in enumerate(trail[:-2]):
        since = trail[i:]
        went_back = any(nearer(b, a) >= FARTHER for n, a in enumerate(since) for b in since[n + 1:])
        between = any(nearer(start, m) > 0 and nearer(m, last) > 0 for m in since[1:-1])
        if nearer(start, last) >= CLOSER and between and not went_back:
            return True
    return False


def follow(p: dict, new: bool, now: float) -> None:
    """Starts, moves on or ends a phone's trip home, from its trail, whose last reading may be new."""
    trail, trip = p["trail"], p.get("trip")
    if trip is None:
        if new and starts_trip(trail):
            p["trip"] = {"nearest": trail[-1], "moved": trail[-1][0]}
        return
    last = trail[-1] if trail else trip["nearest"]
    if nearer(trip["nearest"], last) > 0:
        trip.update(nearest=last, moved=last[0])
    if nearer(last, trip["nearest"]) >= FARTHER or now - trip["moved"] >= STOPPED:
        p.pop("trip")
        p["trail"] = trail[-1:]     # what made this trip never makes another


def decide(kept: dict, now: float) -> str:
    """The house's state from what each phone last said, keeping the one it is in when that can't be told."""
    people = kept["people"].values()
    fresh = [p for p in people if now - p.get("seen", 0) <= STALE]
    placed = [p for p in fresh if p.get("place") in ("home", "away")]
    unknown = [p for p in fresh if p.get("place") == "unknown"]
    house = kept.get("house")
    if any(p.get("place") == "home" for p in people):   # home holds until a reading clearly says otherwise
        kept.pop("lost", None)
        kept.pop("empty", None)
        return "here"
    if any(p.get("trip") for p in fresh):
        kept.pop("lost", None)
        kept.pop("empty", None)
        return "coming"
    if unknown:                         # away with no distance may be on the way, never empty, for an hour
        first = "lost" not in kept
        kept.pop("empty", None)
        kept.setdefault("lost", now)
        if house == "gone" and first:   # one such reading says too little to call an empty house back
            return "gone"
        return "here" if house == "here" or now - kept["lost"] >= LOST_AFTER else "coming"
    if len(placed) < len(kept["people"]):
        kept.setdefault("lost", now)
        return "here" if now - kept["lost"] >= LOST_AFTER else house or "here"
    kept.pop("lost", None)
    if house == "gone":
        return "gone"
    kept.setdefault("empty", now)
    return "gone" if now - kept["empty"] >= GONE_AFTER else house or "here"


def note(kept: dict, who: str, r: dict, now: float) -> None:
    """Takes one phone's reading into kept."""
    p = kept["people"].setdefault(who, {})
    p["why"] = r.get("why")
    p["trail"] = [e for e in p.get("trail", []) if len(e) == 3 and now - e[0] <= TRAIL]
    if r["place"] and p.get("place") == "home" and r["place"] != "home" and not clearly_out(r):
        p["held"] = f"read {r['place']}" + (f" at {r['miles']} miles" if r.get("miles") is not None else "")
        return
    if r["place"]:
        p.pop("held", None)
        p.update(place=r["place"], seen=r["seen"])
    if r["place"] == "home":
        p["trail"] = []
        p.pop("trip", None)
        if r["town"] != "Home":
            p["home_town"] = r["town"]
        return
    trail = p["trail"]
    new = r["place"] == "away" and r.get("miles") is not None and (not trail or r["seen"] > trail[-1][0] + 30)
    if new:
        trail.append([round(r["seen"]), r["miles"], r.get("off", 0)])
    follow(p, new, now)


def clearly_out(r: dict) -> bool:
    """A reading that puts the phone outside home beyond what the reading itself may be off by."""
    return r["place"] == "away" and r.get("miles") is not None and r["miles"] - r.get("off", 0) > CLEARLY_OUT


def keep_reading(path: Path, now: float, read: dict, house: str) -> None:
    """One line a look: when, each phone's [place, miles, off, when it was seen], and the house it made."""
    path.parent.mkdir(parents=True, exist_ok=True)
    people = {who: [r["place"], r.get("miles"), r.get("off", 0), r.get("seen") and round(r["seen"])]
              for who, r in read.items()}
    with path.open("a") as f:
        f.write(json.dumps({"at": round(now), "people": people, "house": house}) + "\n")
    lines = path.read_text().splitlines(keepends=True)
    if len(lines) > KEEP_READINGS * 1.1:
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(lines[-KEEP_READINGS:]))
        tmp.replace(path)


def replay(path: Path) -> dict:
    """The kept readings through note() and decide() from the first on: each change of the house, and how many
    times it was called back to `coming` with nobody arriving."""
    kept, changes = {"people": {}}, []
    for line in path.read_text().splitlines():
        look = json.loads(line)
        for who, (place, miles, off, seen) in look["people"].items():
            note(kept, who, {"place": place, "miles": miles, "off": off, "seen": seen, "town": "Home"}, look["at"])
        house = decide(kept, look["at"])
        if house != kept.get("house"):
            changes.append([look["at"], kept.get("house"), house])
            kept["house"] = house
    empty = sum(a[1:] == ["gone", "coming"] and b[1:] == ["coming", "gone"] for a, b in zip(changes, changes[1:]))
    return {"changes": changes, "trips_with_no_arrival": empty}
