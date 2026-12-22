#!/usr/bin/env python3
"""Every routine as one list: crontab lines (named by the first sentence of the comment above each)
and owner systemd timers. Run by itself it prints the list; `brief` prints a line for each, for a chat to read."""
import calendar
import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the top of server/, for the imports below
from utils.spoken_forms.SpokenFormUtility import cap
from utils.files.FileUtility import read_json, write_text_atomic

log = logging.getLogger("voice")

HOME = Path.home()
LOGS = HOME / "routine-logs"
DATA = Path(os.environ.get("VOICE_DATA", Path(__file__).resolve().parents[2] / "data"))
# `crontab -l` fails inside the voice service (no setgid helper), so it reads this copy, which
# ops/voice-autodeploy.sh refreshes every minute.
CRONTAB_COPY = DATA / "crontab.txt"

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
SCRIPT = re.compile(r"(/[\w./~-]+\.(?:sh|py|mjs|js))\b")
# Cron runs almost every job as `routine-run.py <id> -- <command>`. The wrapper is not the routine: the
# id is, and each of its runs is a line in the ledger (start UTC, id, outcome, exit, seconds, reason).
WRAPPED = re.compile(r"routine-run\.py\s+([\w.-]+)\s+--\s+")
LEDGER = LOGS / "run-ledger.tsv"
LOGFILE = re.compile(r">>?\s*(/[\w./~-]+\.log)\b")


def _field(spec, lo, hi):
    """The values one crontab field allows, as a set."""
    out = set()
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            step = max(1, int(s))
        if part in ("*", ""):
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
        else:
            a = b = int(part)
            if step > 1:
                b = hi
        out.update(range(a, b + 1, step))
    if hi == 7 and 7 in out:   # day of week: 7 is Sunday too
        out.discard(7)
        out.add(0)
    return out


def next_run(fields, now=None):
    """When five crontab fields fire next, in seconds since 1970 (None past eight days)."""
    try:
        mins, hours = _field(fields[0], 0, 59), _field(fields[1], 0, 23)
        dom, mon, dow = _field(fields[2], 1, 31), _field(fields[3], 1, 12), _field(fields[4], 0, 7)
    except ValueError:
        return None
    dom_any, dow_any = fields[2] == "*", fields[4] == "*"
    t = int((now or time.time()) // 60 + 1) * 60
    end = t + 8 * 86400
    while t < end:
        lt = time.localtime(t)
        if lt.tm_mon in mon and lt.tm_hour in hours and lt.tm_min in mins:
            wd = (lt.tm_wday + 1) % 7
            if dom_any and dow_any:
                day = True
            elif dom_any:
                day = wd in dow
            elif dow_any:
                day = lt.tm_mday in dom
            else:
                day = lt.tm_mday in dom or wd in dow
            if day:
                return t
            t += ((23 - lt.tm_hour) * 60 + (60 - lt.tm_min)) * 60
            continue
        if lt.tm_hour not in hours:
            t += (60 - lt.tm_min) * 60
        else:
            t += 60
    return None


def _clock(h, m=0):
    suffix = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d} {suffix}" if m else f"{h12} {suffix}"


def _and(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _days(spec):
    if spec == "*":
        return ""
    d = sorted(_field(spec, 0, 7))
    if d == [1, 2, 3, 4, 5]:
        return "Weekdays"
    if d == [0, 6]:
        return "Weekends"
    if d == [1, 2, 3, 4, 5, 6]:
        return "Monday to Saturday"
    if len(d) == 1:
        return DAYS[d[0]] + "s"
    return _and(SHORT[x] for x in d)


def say_schedule(fields):
    """Five crontab fields in a few plain words."""
    m, h, dom, mon, dow = fields
    days = _days(dow)
    try:
        mins = sorted(_field(m, 0, 59))
        hours = sorted(_field(h, 0, 23))
    except ValueError:
        return " ".join(fields)
    if dom != "*" or mon != "*":
        when = f"On day {dom}" + ("" if mon == "*" else f" of month {mon}")
        if len(mins) == 1 and len(hours) == 1:
            return f"{when} at {_clock(hours[0], mins[0])}"
        return when
    on_days = f", {days.lower() if days in ('Weekdays', 'Weekends') else days}" if days else ""
    if len(mins) > 1:
        gaps = {b - a for a, b in zip(mins, mins[1:])}
        if len(gaps) == 1 and (60 - mins[-1] + mins[0]) in gaps:
            base = f"Every {gaps.pop()} minutes"
        elif len(mins) == 2:
            base = "Twice an hour"
        else:
            base = f"{len(mins)} times an hour"
        if h == "*":
            return base + on_days
        if len(hours) > 1 and hours == list(range(hours[0], hours[-1] + 1)):
            span = f"{_clock(hours[0])} to {_clock((hours[-1] + 1) % 24)}"
            return f"{base}, {span}" + on_days
        return f"{base} at {_and(_clock(x) for x in hours)}"
    minute = mins[0]
    if h == "*":
        base = "Every hour" + (f" at :{minute:02d}" if minute else "")
        return base + on_days
    if len(hours) == 1:
        return f"{days or 'Every day'} at {_clock(hours[0], minute)}"
    if len(hours) > 1 and minute == 0 and len({b - a for a, b in zip(hours, hours[1:])}) == 1 \
            and hours[0] == 0 and 24 % (hours[1] - hours[0]) == 0:
        return f"Every {hours[1] - hours[0]} hours"
    times = _and(_clock(x, minute) for x in hours)
    return f"{days or 'Every day'} at {times}"


def _flat(v):
    """A value as one line of text, "" for nothing."""
    return " ".join(str(v or "").split())


def _prose(lines):
    return _flat(" ".join(lines))


def _name_from(comment):
    """The routine's name from the first sentence of its comment, and the rest as what it does."""
    parts = re.split(r"((?<=[.!?])\s+|:\s)", comment, maxsplit=1)
    first, rest = parts[0], (parts[2] if len(parts) > 2 else "")
    if rest[:1].islower():
        rest = cap(rest)
    first = re.sub(r"\s*\([^)]*\)", "", first).strip().rstrip(".")
    first = re.sub(r"^(The|A|An)\s+", "", first)
    first = re.sub(r"\s+routine$", "", first, flags=re.I)
    if not first or len(first) > 48:
        return "", comment
    return cap(first), rest


def _pretty(stem):
    stem = re.sub(r"[-_](run|tick)$", "", stem)
    text = " ".join(w.upper() if len(w) <= 2 else w for w in re.split(r"[-_]", stem))
    return cap(text)


def _stem(path):
    return re.sub(r"\.(sh|py|mjs|js)$", "", os.path.basename(path))


def _rid(stem):
    return re.sub(r"[-_](run|tick)$", "", stem).replace("_", "-")


def _crontab():
    try:
        r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            try:
                write_text_atomic(CRONTAB_COPY, r.stdout)
            except OSError:
                pass
            return r.stdout
    except (OSError, subprocess.SubprocessError, ValueError) as e:      # ValueError: text that isn't UTF-8
        log.warning("crontab -l failed (%s); using the saved copy", e)
    try:
        return CRONTAB_COPY.read_text()
    except OSError:
        return ""


def _parse_lines(text):
    """Every line that runs something, as {fields, cmd, comment (lines), shared}."""
    out, block, gap, after_line = [], [], False, False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            gap = True
            continue
        if line.startswith("#"):
            if gap or after_line or not block:
                block = []
            block.append(line.lstrip("#").strip())
            gap = after_line = False
            continue
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", line):
            continue
        if line.startswith("@"):
            parts = line.split(None, 1)
            alias = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *",
                     "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *"}.get(parts[0])
            if not alias or len(parts) < 2:
                continue
            fields, cmd = alias.split(), parts[1]
        else:
            parts = line.split(None, 5)
            if len(parts) < 6:
                continue
            fields, cmd = parts[:5], parts[5]
        out.append({"fields": fields, "cmd": cmd, "comment": block})
        gap, after_line = False, True
    count = {}
    for e in out:
        count[id(e["comment"])] = count.get(id(e["comment"]), 0) + 1
    for e in out:
        e["shared"] = count[id(e["comment"])] > 1
    return out


def _script(cmd):
    found = [p for p in SCRIPT.findall(WRAPPED.sub("", cmd)) if not p.endswith("with-credential.py")]
    return found[0] if found else ""


def _ledger():
    """Each routine's last run that did something, by id. One that found the last still going is a skip."""
    last = {}
    try:
        with open(LEDGER, encoding="utf-8", errors="replace") as rows:
            for row in rows:
                parts = row.rstrip("\n").split("\t")
                if len(parts) < 5 or parts[2] == "skip":
                    continue
                try:
                    at = calendar.timegm(time.strptime(parts[0], "%Y-%m-%dT%H:%M:%SZ"))
                except ValueError:
                    continue
                said = re.sub(r"^ROUTINE-STATUS:\s*\w+\s*", "", parts[5] if len(parts) > 5 else "")
                last[parts[1]] = {"at": at, "outcome": "failed" if parts[2] == "fail" else parts[2], "reason": said}
    except OSError:
        pass
    return last


def _status(rid):
    return read_json(LOGS / f"{rid}.status.json")


def _mtime(p):
    try:
        return Path(p).stat().st_mtime
    except OSError:
        return None


def _log_for(rid, cmd, status):
    named = LOGFILE.findall(cmd)
    cands = []
    if status and status.get("log"):
        cands.append(LOGS / status["log"])
    cands += [Path(x) for x in named]
    cands += [LOGS / f"{rid}-latest.log", LOGS / f"{rid}.log", LOGS / f"{rid}-last.log"]
    for c in cands:
        if c.exists():
            return c
    newest = sorted(LOGS.glob(f"{rid}-2*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    return newest[0] if newest else None


def _running(wrapped, script, procs):
    mark = f"routine-run.py {wrapped} " if wrapped else script
    return bool(mark) and any(mark in p for p in procs)


def _procs():
    try:
        return subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, timeout=5).stdout.splitlines()
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def _keyed(text):
    """_parse_lines with each entry's routine id (`key`, as the list shows it after "core:"), its
    script and its stem; a second line of the same script is <id>-2."""
    seen = {}
    for e in _parse_lines(text):
        script = _script(e["cmd"])
        run = WRAPPED.search(e["cmd"])
        wrapped = run.group(1) if run else ""
        stem = wrapped or _stem(script) if wrapped or script else re.sub(r"\W+", "-", e["cmd"].split()[0]).strip("-")
        rid = _rid(stem)
        e.update(wrapped=wrapped, script=script, stem=stem, rid=rid, key=rid if rid not in seen else f"{rid}-{seen[rid] + 1}")
        seen[rid] = seen.get(rid, 0) + 1
        yield e


def cron_routines(now=None):
    procs, ledger = _procs(), _ledger()
    rows = []
    for e in _keyed(_crontab()):
        fields, cmd, block, shared = e["fields"], e["cmd"], e["comment"], e["shared"]
        script, stem, rid, key = e["script"], e["stem"], e["rid"], e["key"]
        comment = _prose(block)
        named, about = _name_from(comment) if not shared else ("", comment)
        name = named or _pretty(stem)
        if " " not in name and _pretty(stem).lower().startswith(name.lower() + " "):
            name = _pretty(stem)
        name = name.replace(" -> ", " to ")
        status = _status(rid)
        log = _log_for(rid, cmd, status)
        marks = [status.get("at") if status else None, _mtime(log) if log else None,
                 _mtime(LOGS / f"{rid}.tick.json")]
        run = ledger.get(e["wrapped"])
        last = run["at"] if run else max((m for m in marks if m), default=None)
        went = run["outcome"] if run else ("ok" if status.get("exit") == 0 else "failed") if status else ""
        result = "running" if _running(e["wrapped"], script, procs) else went
        summary = (run["reason"] if run and went != "ok" else "") or (status or {}).get("summary") or ""
        rows.append({
            "id": f"core:{key}", "name": name, "about": about[:900],
            "schedule": say_schedule(fields), "cron": " ".join(fields),
            "next": next_run(fields, now), "last": last, "result": result, "went": went,
            "summary": summary[:400], "kind": "cron", "on": "core",
            "enabled": True,
        })
    return rows


def _systemctl(*args):
    try:
        return subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def _usec(v):
    try:
        v = int(v)
        return v / 1e6 if v > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def timer_routines():
    try:
        timers = json.loads(_systemctl("list-timers", "--all", "--output=json", "--no-pager") or "[]")
    except ValueError:
        timers = []
    rows = []
    for t in timers:
        unit, service = t.get("unit") or "", t.get("activates") or ""
        if not unit or not service:
            continue
        info = {}
        for line in _systemctl("show", service, "-p", "Description", "-p", "FragmentPath", "-p", "Result",
                               "-p", "ActiveState", "-p", "ExecMainStatus").splitlines():
            k, _, v = line.partition("=")
            info[k] = v
        if not info.get("FragmentPath", "").startswith("/etc/systemd/"):
            continue
        shown = _systemctl("show", unit, "-p", "Description", "-p", "TimersCalendar", "-p", "TimersMonotonic")
        tdesc = next((l[12:] for l in shown.splitlines() if l.startswith("Description=")), "")
        cals = re.findall(r"OnCalendar=([^;]+?)\s*;", shown)
        monos = re.findall(r"OnUnit(?:Active|Inactive)USec=([^;]+?)\s*;", shown)
        if cals:
            daily = [c for c in cals if re.fullmatch(r"(\*-\*-\*\s+)?\d{1,2}:\d{2}(:\d{2})?", c.strip())]
            if daily and len(cals) > 1:
                schedule = f"{_say_calendar(daily[0].strip())}, catching up hourly"
            else:
                schedule = _say_calendar(cals[0].strip())
        elif monos:
            schedule = f"Every {_say_span(monos[0].strip())}"
        else:
            schedule = ""
        desc = re.sub(r"\s*\(.*?\)", "", info.get("Description") or "").strip()
        rid = unit.replace(".timer", "")
        if desc and len(desc) <= 34:
            name, about = desc, ""
        else:
            name = _pretty(rid)
            # The privacy sweep is named by what it is, never by what it removes.
            about = tdesc if "privacy" in rid else desc
        res = info.get("Result", "")
        result = "running" if info.get("ActiveState") == "activating" else ("ok" if res == "success" else ("failed" if res else ""))
        rows.append({
            "id": f"core:{rid}", "name": cap(name), "about": about,
            "schedule": schedule, "cron": "", "next": _usec(t.get("next")), "last": _usec(t.get("last")),
            "result": result, "summary": "", "kind": "timer", "on": "core", "enabled": True,
        })
    return rows


def _say_span(s):
    m = re.match(r"(?:(\d+)h)?\s*(?:(\d+)min)?\s*(?:(\d+)s)?", s.replace(" ", ""))
    if not m or not any(m.groups()):
        return s
    h, mi, se = (int(x or 0) for x in m.groups())
    if h and not mi:
        return "hour" if h == 1 else f"{h} hours"
    if mi and not h:
        return "minute" if mi == 1 else f"{mi} minutes"
    if se and not h and not mi:
        return f"{se} seconds"
    return s


def _say_calendar(spec):
    words = {"hourly": "Every hour", "daily": "Every day at midnight", "weekly": "Every Monday at midnight",
             "monthly": "On the first of the month"}
    if spec.lower() in words:
        return words[spec.lower()]
    m = re.match(r"^(?:\*-\*-\*\s+)?(\*|[\d,/]+|\d+\.\.\d+):(\d{2}|\*/\d+|[\d,]+)(?::\d{2})?$", spec)
    if m:
        hour, minute = m.groups()
        if hour == "*" and minute.startswith("*/"):
            return f"Every {minute[2:]} minutes"
        if hour == "*" and minute.isdigit():
            return "Every hour" + (f" at :{minute}" if minute != "00" else "")
        if ".." in hour and minute.isdigit():
            a, b = (int(x) for x in hour.split(".."))
            return f"Every hour at :{minute}, {_clock(a)} to {_clock((b + 1) % 24)}"
        if "/" in hour:
            start, step = hour.split("/")
            return f"Every {step} hours" if start in ("*", "0", "00") else f"Every {step} hours from {_clock(int(start))}"
        if hour.isdigit() and minute.isdigit():
            return f"Every day at {_clock(int(hour), int(minute))}" if minute != "00" else f"Every day at {_clock(int(hour))}"
    return spec


_cache = {"at": 0.0, "rows": []}


def core_routines(fresh=30.0):
    if time.time() - _cache["at"] < fresh:
        return _cache["rows"]
    rows = cron_routines() + timer_routines()
    rows.sort(key=lambda r: (r["next"] is None, r["next"] or 0))
    _cache.update(at=time.time(), rows=rows)
    return rows


_SMALL = {"a", "an", "the", "and", "but", "or", "nor", "for", "so", "yet", "to", "of", "in",
          "on", "at", "by", "as", "per", "via", "vs", "from", "into", "with"}


def title_case(name):
    """A routine's name in title case ("Site Uptime Checks for the Status Page"). Words with inner capitals (iPhone) stay
    as written; small joining words stay lower unless first or last."""
    words = str(name or "").split()
    out = []
    for i, w in enumerate(words):
        if any(c.isupper() for c in w[1:]) or not w[:1].isalpha() and not w[1:2].isalpha():
            out.append(w)
            continue
        parts = w.split("-")
        edge = i == 0 or i == len(words) - 1
        fixed = []
        for j, part in enumerate(parts):
            bare = part.lower().strip("\"'(),.:;!?")
            if bare in _SMALL and not (edge and (j == 0 if i == 0 else j == len(parts) - 1)):
                fixed.append(part.lower())
            else:
                k = next((n for n, c in enumerate(part) if c.isalpha()), None)
                fixed.append(part if k is None else part[:k] + part[k].upper() + part[k + 1:])
        out.append("-".join(fixed))
    return " ".join(out)


def view():
    core = [dict(r) for r in core_routines()]
    for r in core:
        r["name"] = title_case(r.get("name"))
    return {"ok": True, "core": core, "at": time.time()}


def brief(rows):
    """One line for each routine: its name, its schedule, when it last ran and how that went."""
    out = []
    for r in rows:
        last = time.strftime("%a %b %-d, %-I:%M %p", time.localtime(r["last"])) if r.get("last") else "never, or not on record"
        went = r.get("went", "" if r["result"] == "running" else r["result"]) or "none on record"
        line = f'{r["name"]} | {r["schedule"] or "no schedule on record"} | last ran: {last} | result: {went}'
        out.append(line + (" | running now" if r["result"] == "running" else "")
                   + (f' | {" ".join(r["summary"].split())[:160]}' if r.get("summary") else ""))
    return "\n".join(out) or "No routines could be read."


if __name__ == "__main__":
    print(brief(view()["core"]) if "brief" in sys.argv[1:] else json.dumps(view(), indent=1, default=str))
