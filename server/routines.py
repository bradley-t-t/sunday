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
    routines.py run <id>       run one routine made in the app (what its cron line starts)

The app can also change the Core's crontab routines: edit one by chatting with Claude about it,
delete one, or make a new one with Claude's help (see "Changing routines" below). The crontab
is only writable outside the voice service (which allows no setgid helper), so every change goes
through `ssh sunday crontab`, the way the autodeploy reaches this machine; the old crontab is
kept first in data/crontab-backups/. Timers and the routines in Claude are not changed from here.
"""
import fcntl
import json
import os
import re
import subprocess
import sys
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
AI_DIR = HOME / "ai-routines"          # the routines made in the app: <id>.json (what they do) and <id>.sh (what cron starts)
CHATS = DATA / "routine-chats"         # the conversation about each routine (and "new") the app has open
BACKUPS = DATA / "crontab-backups"
# Test hook: a file standing in for the crontab, so the checks never touch the real one.
TEST_CRONTAB = os.environ.get("ROUTINES_TEST_CRONTAB", "")
# Routines the app will not delete or turn off: the deploy that carries every change to this machine.
PROTECTED = {"voice-autodeploy"}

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
    if TEST_CRONTAB:
        return _cron_text()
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
    return [(e["fields"], e["cmd"], e["comment"], e["shared"]) for e in _parse_lines(text)]


def _parse_lines(text):
    """Every line that runs something, as {fields, cmd, comment (lines), shared, line (its index),
    cmt (the indexes of the comment lines above it)}."""
    out, block, bidx, gap, after_line = [], [], [], False, False
    for i, raw in enumerate(text.splitlines()):
        line = raw.strip()
        if not line:
            gap = True
            continue
        if line.startswith("#"):
            if gap or after_line or not block:
                block, bidx = [], []
            block.append(line.lstrip("#").strip())
            bidx.append(i)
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
        out.append({"fields": fields, "cmd": cmd, "comment": block, "cmt": bidx, "line": i})
        gap, after_line = False, True
    count = {}
    for e in out:
        count[id(e["comment"])] = count.get(id(e["comment"]), 0) + 1
    for e in out:
        e["shared"] = count[id(e["comment"])] > 1
    return out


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


def _keyed(text):
    """_parse_lines with each entry's routine id (`key`, as the list shows it after "core:"), its
    script and its stem; a second line of the same script is <id>-2."""
    seen = {}
    for e in _parse_lines(text):
        script = _script(e["cmd"])
        stem = _stem(script) if script else re.sub(r"\W+", "-", e["cmd"].split()[0]).strip("-")
        rid = _rid(stem)
        e.update(script=script, stem=stem, rid=rid, key=rid if rid not in seen else f"{rid}-{seen[rid] + 1}")
        seen[rid] = seen.get(rid, 0) + 1
        yield e


def cron_routines(now=None):
    procs = _procs()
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
        last = max((m for m in marks if m), default=None)
        result = "running" if _running(script, procs) else (
            ("ok" if status.get("exit") == 0 else "failed") if status else "")
        rows.append({
            "id": f"core:{key}", "name": name, "about": about[:900],
            "schedule": say_schedule(fields), "cron": " ".join(fields),
            "next": next_run(fields, now), "last": last, "result": result,
            "summary": (status or {}).get("summary", "")[:400], "kind": "cron", "on": "core",
            "enabled": True, "_log": str(log) if log else "",
            "editable": True, "protected": key in PROTECTED,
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


# ------------------------------------------------------------------ changing routines

class Refused(Exception):
    """A change that can't be made, with the reason in words for the app."""


def _cron_text():
    """The live crontab, read where it can be (ssh sunday: the voice service itself can't)."""
    if TEST_CRONTAB:
        try:
            return Path(TEST_CRONTAB).read_text()
        except OSError:
            return ""
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "sunday", "crontab", "-l"],
                           capture_output=True, text=True, timeout=20)
    except Exception as e:
        raise Refused("I couldn't reach the crontab.") from e
    if r.returncode != 0 or not r.stdout.strip():
        raise Refused("I couldn't read the crontab, so I changed nothing.")
    return r.stdout


def _cron_put(text):
    """Install a new crontab, the old one kept first; the list rereads at once."""
    old = _cron_text()
    if len(text.strip().splitlines()) < max(1, len(old.strip().splitlines()) // 2 - 3):
        raise Refused("That would have emptied the crontab, so I changed nothing.")
    BACKUPS.mkdir(parents=True, exist_ok=True)
    (BACKUPS / (time.strftime("crontab-%Y%m%d-%H%M%S-") + f"{int(time.time() * 1000) % 1000:03d}.txt")).write_text(old)
    for stale in sorted(BACKUPS.glob("crontab-*.txt"))[:-40]:
        stale.unlink(missing_ok=True)
    if TEST_CRONTAB:
        Path(TEST_CRONTAB).write_text(text)
    else:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "sunday", "crontab", "-"],
                           input=text, capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            raise Refused("The crontab didn't take the change.")
        if _cron_text().strip() != text.strip():
            raise Refused("The crontab didn't read back as written.")
    try:
        CRONTAB_COPY.write_text(text)
    except OSError:
        pass
    _cache["at"] = 0.0


class _locked:
    """One change at a time, across the voice server and anything else that calls this."""
    def __enter__(self):
        DATA.mkdir(parents=True, exist_ok=True)
        self.f = open(DATA / "routines.lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _valid_cron(spec):
    """Five crontab fields as a list, or Refused. Numbers, ranges, lists, steps and *: no names or @ words."""
    fields = str(spec or "").split()
    if len(fields) != 5 or not all(re.fullmatch(r"[0-9*/,\-]+", f) for f in fields):
        raise Refused("That schedule isn't five crontab fields (minute hour day month weekday).")
    try:
        for f, lo, hi in zip(fields, (0, 0, 1, 1, 0), (59, 23, 31, 12, 7)):
            got = _field(f, lo, hi)
            if not got or min(got) < lo or max(got) > hi:
                raise ValueError
    except ValueError:
        raise Refused("That schedule has a value out of range.") from None
    return fields


def _comment_lines(name, about):
    import textwrap
    name = " ".join(str(name or "").split()).rstrip(".")
    about = " ".join(str(about or "").split())
    text = f"{name}. {about}".strip() if about else f"{name}."
    return ["# " + l for l in textwrap.wrap(text, 78)] or ["#"]


def _tidy(lines):
    out = []
    for l in lines:
        if not l.strip() and len(out) >= 2 and not out[-1].strip() and not out[-2].strip():
            continue
        out.append(l)
    return "\n".join(out).rstrip("\n") + "\n"


def _entry(text, key):
    e = next((x for x in _keyed(text) if x["key"] == key), None)
    if not e:
        raise Refused("That routine isn't in the crontab (it may be a timer or one in Claude), so it can't be changed here.")
    return e


def _ai_file(e):
    """The record of a routine made in the app, when this entry is one."""
    p = AI_DIR / f"{e['stem']}.json"
    return p if e["script"] == str(AI_DIR / f"{e['stem']}.sh") and p.exists() else None


def edit_routine(key, cron=None, name=None, about=None, prompt=None):
    """Change one crontab routine: its schedule, name, description and (for one made in the app)
    what it does. Returns the sentence of what changed."""
    with _locked():
        text = _cron_text()
        e = _entry(text, key)
        if key in PROTECTED:
            raise Refused("That one carries every change to this machine, so I won't change it from the app.")
        lines = text.splitlines()
        done = []
        if cron:
            fields = _valid_cron(cron)
            if fields != e["fields"]:
                lines[e["line"]] = " ".join(fields) + "  " + e["cmd"]
                done.append("it now runs " + say_schedule(fields).lower())
        if name or about:
            if e["shared"]:
                raise Refused("Its description is shared with other routines, so I can only change its schedule.")
            old_name, old_about = _name_from(_prose(e["comment"]))
            new = _comment_lines(name or old_name or _pretty(e["stem"]), about if about is not None else old_about)
            idx = e["cmt"]
            if idx:
                lines[idx[0]] = "\n".join(new)
                for i in idx[1:]:
                    lines[i] = None
            else:
                lines[e["line"]] = "\n".join(new) + "\n" + lines[e["line"]]
            done.append("its name and description were updated")
        if prompt:
            rec = _ai_file(e)
            if not rec:
                raise Refused("That routine runs a script of its own, which I can't rewrite from here.")
        text2 = _tidy([l for x in lines if x is not None for l in x.split("\n")])
        if done:
            _cron_put(text2)
        if prompt:
            rec = _ai_file(e)
            data = json.loads(rec.read_text())
            data["prompt"] = str(prompt)[:8000]
            rec.write_text(json.dumps(data, indent=1))
            done.append("what it does was rewritten")
    return "; ".join(done)


def delete_routine(key):
    """Remove one crontab routine (its line and its comment), and the files of one made in the app."""
    with _locked():
        text = _cron_text()
        e = _entry(text, key)
        if key in PROTECTED:
            raise Refused("That one carries every change to this machine, so I won't delete it from the app.")
        ai = _ai_file(e)
        drop = {e["line"]} | (set() if e["shared"] else set(e["cmt"]))
        lines = [l for i, l in enumerate(text.splitlines()) if i not in drop]
        _cron_put(_tidy(lines))
        if ai:
            ai.unlink(missing_ok=True)
            (AI_DIR / f"{e['stem']}.sh").unlink(missing_ok=True)
    return key


def _slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40].strip("-") or "routine"
    return re.sub(r"-(run|tick)$", "", s) or "routine"


def create_routine(name, about, cron, prompt):
    """Make a routine that has Claude do `prompt` on a schedule. Returns its id (core:<id>)."""
    name = " ".join(str(name or "").split())[:48].rstrip(".")
    prompt = str(prompt or "").strip()
    if not name or not prompt:
        raise Refused("A routine needs a name and what it should do.")
    fields = _valid_cron(cron)
    with _locked():
        text = _cron_text()
        taken = {e["key"] for e in _keyed(text)} | {p.stem for p in AI_DIR.glob("*.json")}
        base = rid = _slug(name)
        n = 2
        while rid in taken:
            rid, n = f"{base}-{n}", n + 1
        AI_DIR.mkdir(parents=True, exist_ok=True)
        script = AI_DIR / f"{rid}.sh"
        script.write_text("#!/usr/bin/env bash\n# Made in the Sunday app: %s. Runs routines.py run %s.\n"
                          'exec "%s" "%s" run %s\n' % (name, rid, HOME / "voice-assistant/venv/bin/python",
                                                       HOME / "voice-assistant/routines.py", rid))
        script.chmod(0o755)
        (AI_DIR / f"{rid}.json").write_text(json.dumps(
            {"name": name, "about": about, "prompt": prompt[:8000], "created": time.time()}, indent=1))
        line = f"{' '.join(fields)}  flock -n {LOGS}/{rid}.lock {script}"
        try:
            _cron_put(text.rstrip("\n") + "\n\n" + "\n".join(_comment_lines(name, about)) + "\n" + line + "\n")
        except Exception:
            script.unlink(missing_ok=True)
            (AI_DIR / f"{rid}.json").unlink(missing_ok=True)
            raise
    return "core:" + rid


def run_routine(rid):
    """What a routine made in the app does when cron starts it: Claude does its prompt, the
    log and the status file land where the Routines list reads them."""
    rec = json.loads((AI_DIR / f"{rid}.json").read_text())
    LOGS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    log = LOGS / f"{rid}-{stamp}.log"
    task = (f"You are running as the scheduled routine \"{rec['name']}\" on Trenton's Raspberry Pi (Sunday's Core). "
            "Nobody is watching: do the task fully, then end with one plain sentence saying what you did or found.\n\n"
            + rec["prompt"])
    try:
        r = subprocess.run(["claude", "-p", "--model", os.environ.get("VOICE_MODEL", "claude-sonnet-5-5"),
                            "--dangerously-skip-permissions"], input=task, capture_output=True, text=True,
                           cwd=str(HOME), timeout=3600)
        out, code = r.stdout + (("\n" + r.stderr) if r.returncode else ""), r.returncode
    except subprocess.TimeoutExpired:
        out, code = "The run took over an hour and was stopped.", 1
    log.write_text(out)
    last = next((l.strip() for l in reversed(out.splitlines()) if l.strip()), "")
    (LOGS / f"{rid}.status.json").write_text(json.dumps(
        {"routine": rid, "exit": code, "at": time.time(), "log": log.name, "summary": re.sub(r"[*_`#]+", "", last)[:300]}))
    latest = LOGS / f"{rid}-latest.log"
    latest.unlink(missing_ok=True)
    latest.symlink_to(log)
    for old in LOGS.glob(f"{rid}-2*.log"):
        if time.time() - old.stat().st_mtime > 14 * 86400:
            old.unlink(missing_ok=True)
    return code


# ------------------------------------------------------------------ chatting about a routine

CHAT_SYSTEM = """You help Trenton change the routines that run on his Raspberry Pi (Sunday's Core), from the chat in his iPhone app. A routine is a crontab line that runs a script on a schedule. The machine's time zone is America/Chicago.

Reply with ONE JSON object and nothing else, in this shape:
{"reply": "what you say to him: one to three plain sentences, no markdown",
 "action": null or one of the actions below}

Actions (use one ONLY once he has clearly asked for that change, or agreed to what you proposed; while you are still working out what he wants, ask one short question or propose it in the reply, with action null):
  {"edit": {"cron": "five crontab fields", "name": "...", "about": "...", "prompt": "..."}}   change this routine; include only what changes
  {"create": {"name": "short title, under 48 characters", "about": "one or two sentences on what it does", "cron": "five crontab fields", "prompt": "the full instructions Claude will follow on each run"}}   make a new routine
Rules:
- cron is minute hour day-of-month month day-of-week, numbers only (for example "30 7 * * 1-5" is weekdays at 7:30 AM). Convert what he says ("every morning at 7") for him.
- "prompt" is only for a routine that was made in the app (its record below says so). Other routines run a script of their own: you can change their schedule, name and description, never what the script does. Say so plainly if he asks for more.
- A new routine's prompt must be self-contained: Claude runs it alone on the Pi with its tools, with nobody to ask. Write it as instructions, including where results should go (a routine that finds something should say what to do with it).
- Don't over-ask: when a detail is missing, pick a sensible default and say it in the reply for him to correct (a new routine's results are kept in its log, which the app shows). Never put a secret in anything. Keep replies short; he reads them on a phone. Output the JSON object only, with no code fence and no repeat."""


def _chat_file(rid):
    return CHATS / (re.sub(r"[^A-Za-z0-9_-]", "_", rid.replace("core:", "")) + ".json")


def chat_thread(rid):
    try:
        got = json.loads(_chat_file(rid).read_text())
        return got if isinstance(got, list) else []
    except Exception:
        return []


def chat_reset(rid):
    _chat_file(rid).unlink(missing_ok=True)


def _ask_model(prompt, timeout=150):
    DATA.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["claude", "-p", "--model", os.environ.get("VOICE_MODEL", "claude-sonnet-5-5"),
                        "--tools", "", "--setting-sources", "", "--system-prompt", CHAT_SYSTEM],
                       input=prompt, capture_output=True, text=True, timeout=timeout, cwd=str(DATA))
    if r.returncode != 0 or not r.stdout.strip():
        raise Refused("Claude didn't answer. Try again in a moment.")
    return r.stdout


def _json_object(text):
    """The last JSON object in the model's text that has a reply (it sometimes repeats itself)."""
    dec, found = json.JSONDecoder(), None
    for m in re.finditer(r"\{", text):
        try:
            got, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(got, dict) and "reply" in got:
            found = got
    return found or {"reply": text.strip()[:600], "action": None}


def _context(rid):
    if rid == "new":
        keys = ", ".join(e["key"] for e in _keyed(_crontab()))
        return f"He is making a new routine. The routines that already exist: {keys}.\nNow is {time.strftime('%A %Y-%m-%d %H:%M %Z')}."
    row = next((r for r in core_routines(fresh=0) if r["id"] == rid), None)
    if not row or row.get("kind") != "cron":
        raise Refused("That routine can't be changed from the app.")
    e = _entry(_crontab(), rid[5:])
    ai = _ai_file(e)
    made = ""
    if ai:
        made = "\nIt was made in the app. Its record: " + json.dumps(json.loads(ai.read_text()))[:3000]
    return (f"The routine he is looking at: id {rid}, name \"{row['name']}\", schedule \"{row['schedule']}\" "
            f"(cron: {row['cron']}), what it does: \"{row['about']}\", command: {e['cmd'][:300]}, last result: "
            f"{row['result'] or 'unknown'}.{made}\nNow is {time.strftime('%A %Y-%m-%d %H:%M %Z')}.")


def chat(rid, message):
    """One message from the app about a routine (or "new"), answered and, when he has agreed to a
    change, made. Returns {reply, changed, id}; the thread is kept in data/routine-chats."""
    message = " ".join(str(message or "").split())[:2000]
    if not message:
        raise Refused("Say what you'd like changed.")
    if rid != "new" and not rid.startswith("core:"):
        raise Refused("That routine can't be changed from the app.")
    thread = chat_thread(rid)
    context = _context(rid)
    history = "\n".join(f"{'Trenton' if t['role'] == 'user' else 'You'}: {t['text']}" for t in thread[-16:])
    got = _json_object(_ask_model(f"{context}\n\nConversation so far:\n{history or '(none)'}\n\nTrenton: {message}"))
    reply = " ".join(str(got.get("reply") or "").split())[:800]
    action = got.get("action") if isinstance(got.get("action"), dict) else {}
    changed, out_id = False, rid
    try:
        if "create" in action and rid == "new":
            c = action["create"] if isinstance(action["create"], dict) else {}
            out_id = create_routine(c.get("name"), c.get("about"), c.get("cron"), c.get("prompt"))
            changed = True
        elif "edit" in action and rid != "new":
            c = action["edit"] if isinstance(action["edit"], dict) else {}
            if edit_routine(rid[5:], c.get("cron"), c.get("name"), c.get("about"), c.get("prompt")):
                changed = True
    except Refused as e:
        reply = f"{reply} But I couldn't make the change: {e}".strip()
    if not reply:
        reply = "Done." if changed else "I didn't catch that. What would you like changed?"
    thread += [{"role": "user", "text": message, "at": time.time()}, {"role": "assistant", "text": reply, "at": time.time()}]
    CHATS.mkdir(parents=True, exist_ok=True)
    _chat_file(rid).write_text(json.dumps(thread[-60:]))
    if changed and rid == "new":
        chat_reset("new")
    return {"reply": reply, "changed": changed, "id": out_id, "thread": chat_thread(rid)}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "log":
        print("\n".join(log_tail(sys.argv[2]) or []))
    elif len(sys.argv) > 2 and sys.argv[1] == "run":
        sys.exit(run_routine(sys.argv[2]))
    elif len(sys.argv) > 1 and sys.argv[1] == "keep":
        got = json.load(sys.stdin)
        print(keep_claude(got.get("routines", []) if isinstance(got, dict) else got))
    else:
        print(json.dumps(view(), indent=1, default=str))
