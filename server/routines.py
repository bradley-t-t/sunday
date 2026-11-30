#!/usr/bin/env python3
"""Every routine Sunday knows of, as one list: the Core's own and the ones in Claude.

The Core's routines are what this machine runs on a clock: every line of its crontab, and
every systemd timer an owner installed (the operating system's own housekeeping timers are
left out). Each is read where it already lives, so nothing has to be registered here:

  name      the first sentence of the comment written above the crontab line ("# The
            speech audit. Hourly check ...") with "The" and "routine" taken off, or, for a
            comment shared by several lines, the script the line runs; a timer's Description
  about     the rest of that comment, as prose
  schedule  the crontab's five fields said in words ("Weekdays at 7:00 AM")
  next      when it fires next, worked out from those fields; systemd's own answer for a timer
  last      when it last ran: the routine's status file (routine-logs/<id>.status.json, which
            the Claude routines write), else its log's last change; systemd's for a timer
  result    "running" while its script is in the process list, else "ok" or "failed" from the
            status file or the service's result, else "" where nothing says
  summary   the status file's one-line summary of the last run, where it has one

The routines in Claude (the scheduled tasks of the Claude app, which follow the account
rather than a machine) are not readable from here: they are read through the Sunday app's
own claude.ai sign-in on a computer, which passes its list on to this machine
(data/claude-routines.json) so the phone sees the same list.

    routines.py list           the whole list as JSON
    routines.py log <id>       the end of one routine's latest log
    routines.py keep           keep the Claude routines a computer read (JSON on stdin)
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

HOME = Path.home()
LOGS = HOME / "routine-logs"
DATA = Path(os.environ.get("VOICE_DATA", Path(__file__).resolve().parent / "data"))
CLAUDE_FILE = DATA / "claude-routines.json"
# The voice server's service allows no setgid helper, so `crontab -l` fails inside it; cron keeps
# a copy of the crontab here for it (ops/voice-autodeploy.sh, every five minutes), and every read
# that works outside the service refreshes it.
CRONTAB_COPY = DATA / "crontab.txt"

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
SCRIPT = re.compile(r"(/[\w./~-]+\.(?:sh|py|mjs|js))\b")
LOGFILE = re.compile(r">>?\s*(/[\w./~-]+\.log)\b")


# ------------------------------------------------------------------ cron fields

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
    # Several times an hour.
    if len(mins) > 1:
        gaps = {b - a for a, b in zip(mins, mins[1:])}
        if len(gaps) == 1 and (60 - mins[-1] + mins[0]) in gaps:
            base = f"Every {gaps.pop()} minutes"
        elif len(mins) == 2:
            base = "Twice an hour"
        else:
            base = f"{len(mins)} times an hour"
        if h == "*":
            return base + (f", {days.lower() if days in ('Weekdays', 'Weekends') else days}" if days else "")
        if len(hours) > 1 and hours == list(range(hours[0], hours[-1] + 1)):
            span = f"{_clock(hours[0])} to {_clock((hours[-1] + 1) % 24)}"
            return f"{base}, {span}" + (f", {days.lower()}" if days in ("Weekdays", "Weekends") else (f", {days}" if days else ""))
        return f"{base} at {_and(_clock(x) for x in hours)}"
    minute = mins[0]
    if h == "*":
        base = "Every hour" + (f" at :{minute:02d}" if minute else "")
        return base + (f", {days.lower()}" if days in ("Weekdays", "Weekends") else (f", {days}" if days else ""))
    if len(hours) == 1:
        return f"{days or 'Every day'} at {_clock(hours[0], minute)}"
    if len(hours) > 1 and minute == 0 and len({b - a for a, b in zip(hours, hours[1:])}) == 1 \
            and hours[0] == 0 and 24 % (hours[1] - hours[0]) == 0:
        return f"Every {hours[1] - hours[0]} hours"
    times = _and(_clock(x, minute) for x in hours)
    return f"{days or 'Every day'} at {times}"


# ------------------------------------------------------------------ the crontab

def _prose(lines):
    return " ".join(" ".join(lines).split())


def _name_from(comment):
    """The routine's name from the first sentence of its comment, and the rest as what it does."""
    parts = re.split(r"((?<=[.!?])\s+|:\s)", comment, maxsplit=1)
    first, rest = parts[0], (parts[2] if len(parts) > 2 else "")
    if rest[:1].islower():
        rest = rest[:1].upper() + rest[1:]
    first = re.sub(r"\s*\([^)]*\)", "", first).strip().rstrip(".")
    first = re.sub(r"^(The|A|An)\s+", "", first)
    first = re.sub(r"\s+routine$", "", first, flags=re.I)
    if not first or len(first) > 48:
        return "", comment
    return first[:1].upper() + first[1:], rest


def _pretty(stem):
    stem = re.sub(r"[-_](run|tick)$", "", stem)
    text = " ".join(w.upper() if len(w) <= 2 else w for w in re.split(r"[-_]", stem))
    return text[:1].upper() + text[1:]


def _stem(path):
    return re.sub(r"\.(sh|py|mjs|js)$", "", os.path.basename(path))


def _rid(stem):
    return re.sub(r"[-_](run|tick)$", "", stem).replace("_", "-")


def _crontab():
    try:
        r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            try:
                tmp = CRONTAB_COPY.with_suffix(".tmp")
                tmp.write_text(r.stdout)
                tmp.replace(CRONTAB_COPY)
            except OSError:
                pass
            return r.stdout
    except Exception:
        pass
    try:
        return CRONTAB_COPY.read_text()
    except OSError:
        return ""


def _parse_crontab(text):
    """[(fields, command, comment lines, shared)] for every line that runs something."""
    out, block, gap, blocks, after_line = [], [], False, [], False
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
        blocks.append(id(block))
        out.append([fields, cmd, block])
        gap, after_line = False, True
    shared = {b for b in blocks if blocks.count(b) > 1}
    return [(f, c, b, id(b) in shared) for f, c, b in out]


def _script(cmd):
    found = [p for p in SCRIPT.findall(cmd) if not p.endswith("with-credential.py")]
    return found[0] if found else ""


def _status(rid):
    try:
        return json.loads((LOGS / f"{rid}.status.json").read_text())
    except Exception:
        return None


def _mtime(p):
    try:
        return Path(p).stat().st_mtime
    except Exception:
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


def _running(script, procs):
    return bool(script) and any(script in p for p in procs)


def _procs():
    try:
        return subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, timeout=5).stdout.splitlines()
    except Exception:
        return []


def cron_routines(now=None):
    procs = _procs()
    rows, seen = [], {}
    for fields, cmd, block, shared in _parse_crontab(_crontab()):
        script = _script(cmd)
        stem = _stem(script) if script else re.sub(r"\W+", "-", cmd.split()[0]).strip("-")
        rid = _rid(stem)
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
        last = max((m for m in marks if m), default=None)
        result = "running" if _running(script, procs) else (
            ("ok" if status.get("exit") == 0 else "failed") if status else "")
        key = rid if rid not in seen else f"{rid}-{seen[rid] + 1}"
        seen[rid] = seen.get(rid, 0) + 1
        rows.append({
            "id": f"core:{key}", "name": name, "about": about[:900],
            "schedule": say_schedule(fields), "cron": " ".join(fields),
            "next": next_run(fields, now), "last": last, "result": result,
            "summary": (status or {}).get("summary", "")[:400], "kind": "cron", "on": "core",
            "enabled": True, "_log": str(log) if log else "",
        })
    return rows


# ------------------------------------------------------------------ systemd timers

def _systemctl(*args):
    try:
        return subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return ""


def _usec(v):
    try:
        v = int(v)
        return v / 1e6 if v > 0 else None
    except Exception:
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
            "id": f"core:{rid}", "name": name[:1].upper() + name[1:], "about": about,
            "schedule": schedule, "cron": "", "next": _usec(t.get("next")), "last": _usec(t.get("last")),
            "result": result, "summary": "", "kind": "timer", "on": "core", "enabled": True,
            "_unit": service,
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


# ------------------------------------------------------------------ Claude's, as passed on

def claude_routines():
    try:
        got = json.loads(CLAUDE_FILE.read_text())
    except Exception:
        return [], None
    rows = got.get("routines") if isinstance(got, dict) else None
    return (rows if isinstance(rows, list) else []), got.get("at") if isinstance(got, dict) else None


def _when(v):
    """Seconds since 1970 from an ISO time or a number of seconds or milliseconds."""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return v / 1000 if v > 1e12 else v
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def keep_claude(rows):
    """The routines a computer read from claude.ai, kept for the phone and said in words here.

    Each row as the computer passes it: {id, name, enabled, cron, next, last, prompt, model,
    kind}, where cron may carry claude.ai's CRON_TZ= prefix."""
    clean = []
    for r in rows[:200]:
        if not isinstance(r, dict) or not r.get("name"):
            continue
        cron = re.sub(r"^CRON_TZ=\S+\s+", "", str(r.get("cron") or "")).split()
        enabled = r.get("enabled") is not False
        schedule = say_schedule(cron) if len(cron) == 5 else ("Once" if r.get("next") else "")
        clean.append({
            "id": "cloud:" + re.sub(r"[^A-Za-z0-9_-]", "", str(r.get("id") or ""))[:60],
            "name": str(r["name"])[:120], "about": " ".join(str(r.get("prompt") or "").split())[:900],
            "schedule": schedule, "cron": " ".join(cron),
            "next": _when(r.get("next")) if enabled else None, "last": _when(r.get("last")),
            "result": "" if enabled else "paused", "enabled": enabled,
            "summary": "", "kind": str(r.get("kind") or "task")[:40], "on": "cloud",
            "model": str(r.get("model") or "")[:60],
        })
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = CLAUDE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"at": time.time(), "routines": clean}))
    tmp.replace(CLAUDE_FILE)
    return len(clean)


# ------------------------------------------------------------------ the list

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
    """A routine's name in title case ("Transcripts Sync", "Call List to Pipeline"), every
    screen alike. A word already carrying a capital past its first letter (RH, OneTickBot,
    iPhone) is kept as written; small joining words stay lower unless they open or close it."""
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
    core = [{k: v for k, v in r.items() if not k.startswith("_")} for r in core_routines()]
    cloud, cloud_at = claude_routines()
    for r in core + cloud:
        r["name"] = title_case(r.get("name"))
    return {"ok": True, "core": core, "cloud": cloud, "cloud_at": cloud_at, "at": time.time()}


def log_tail(rid, lines=40):
    """The end of one routine's latest log, as lines (secrets are never in these logs, but
    anything that looks like a key is masked all the same)."""
    row = next((r for r in core_routines(fresh=300) if r["id"] == rid), None)
    if not row:
        return None
    if row.get("_unit"):
        try:
            out = subprocess.run(["journalctl", "-u", row["_unit"], "-n", str(lines), "--no-pager", "-o", "short"],
                                 capture_output=True, text=True, timeout=10).stdout
        except Exception:
            out = ""
    else:
        p = row.get("_log")
        if not p:
            return []
        try:
            with open(p, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - 24000))
                out = f.read().decode("utf-8", "replace")
        except Exception:
            return []
    text = re.sub(r"(sk-[A-Za-z0-9_-]{8})[A-Za-z0-9_-]+|(gh[pousr]_)[A-Za-z0-9]{20,}|(eyJ)[A-Za-z0-9._-]{30,}",
                  lambda m: (m.group(1) or m.group(2) or m.group(3)) + "…", out)
    return [ln[:400] for ln in text.splitlines()[-lines:]]


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "log":
        print("\n".join(log_tail(sys.argv[2]) or []))
    elif len(sys.argv) > 1 and sys.argv[1] == "keep":
        got = json.load(sys.stdin)
        print(keep_claude(got.get("routines", []) if isinstance(got, dict) else got))
    else:
        print(json.dumps(view(), indent=1, default=str))
