"""How jobs are said aloud: their labels, how long they have run, and the line for one that failed."""

import re
import time

from constants.jobs.JobConfig import FINAL, JOB_HOURS, LIMIT_WAITING, MAC_WAITING, MAC_WAIT_HOURS, log
from utils.spoken_forms.SpokenFormUtility import ONES, TENS, cap


def _config():
    """OwnerConfig, imported on use so render() can fall back when it is missing."""
    from constants.profiles import OwnerConfig as owner_config
    return owner_config


_render_logged = False      # the names failing to fill in is logged once, not on every line


def render(text: str) -> str:
    global _render_logged
    try:
        return _config().render(text)
    except Exception as e:
        # No owner_config at all is expected; it has the built-in names instead.
        if not isinstance(e, ImportError) and not _render_logged:
            _render_logged = True
            log.exception("could not fill the names in; using the built-in ones")
        return text.replace("{assistant}", "Sunday").replace("{user}", "him").replace("{he}", "he") \
            .replace("{him}", "him").replace("{his}", "his").replace("{He}", "He").replace("{His}", "His")


def words(n: int) -> str:
    n = int(n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else "-" + ONES[n % 10])
    return str(n)


def since_phrase(secs: float) -> str:
    m = max(0.0, secs) / 60
    if m < 1:
        return "just started"
    if m < 1.5:
        return "about a minute in"
    if m < 59.5:
        return f"about {words(round(m))} minutes in"
    h = m / 60
    if h < 1.25:
        return "about an hour in"
    if h < 1.75:
        return "about an hour and a half in"
    return f"about {words(round(h))} hours in"


def ago_phrase(secs: float) -> str:
    m = max(0.0, secs) / 60
    if m < 1:
        return "just now"
    if m < 1.5:
        return "about a minute ago"
    if m < 59.5:
        return f"about {words(round(m))} minutes ago"
    return "about an hour ago" if m < 90 else f"about {words(round(m / 60))} hours ago"


_DOUBLE = set(("run set get put cut stop ship plan sit hit shut drop swap chat map scan tap trim wrap zip dig log "
               "plug tag pin spin grab skip strip step chop shop quit sum admit commit submit omit refer prefer begin "
               "forget upset regret control rerun reset debug prep rip jog rub scrub snap flip slip trip pat bet let "
               "vet sip tip hug mop hop nod pad plot spot fit chip clip crop prop drag flag blog jam ban bin bug").split())


def gerund(v: str) -> str:
    if v in ("be", "see", "flee", "agree", "free", "guarantee", "ski"):
        return v + "ing"
    if v.endswith("ie"):
        return v[:-2] + "ying"
    if v in _DOUBLE:
        return v + v[-1] + "ing"
    if v.endswith("e") and not v.endswith(("ee", "ye", "oe")) and len(v) > 2:
        return v[:-1] + "ing"
    return v + "ing"


_LEAD = re.compile(r"^(?:(?:please|ok(?:ay)?|so|hey|sunday|now)[,\s]+|(?:can|could|would|will) you\s+|"
                   r"i (?:want|need|'d like) you to\s+|go ahead and\s+|start a job (?:to|that)\s+)+", re.I)
_CUT_SOON = {"when", "if", "so", "because", "since", "while", "before", "after", "until", "unless", "then", "which",
             "using", "via", "whenever", "once", "but"}
_CUT_LATER = {"for", "in", "on", "at", "with", "from", "to", "by", "into", "about", "and", "or"}
_TRAIL = {"the", "a", "an", "of", "to", "for", "on", "in", "at", "with", "and", "or", "my", "his", "its", "their",
          "our", "your", "that", "this", "here", "there", "now", "please"}
_NOT_VERB = {"the", "a", "an", "my", "his", "her", "our", "their", "your", "this", "that", "these", "those", "it",
             "its", "there", "what", "how", "why", "where", "who", "which", "all", "some", "any", "no", "job", "task"}


def label_for(task: str) -> str:
    """A few words for a job that read well after "running:", from its task: "Hide the game
    overlay in games" is "hiding the game overlay"."""
    # A sentence ends at a stop followed by a space, so "done.txt" stays whole.
    first = re.split(r"[.!?](?:\s|$)|[;:\n(]|,\s|\s[-\u2013\u2014]\s", (task or "").strip(), maxsplit=1)[0]
    first = _LEAD.sub("", first.strip())
    out = []
    for i, w in enumerate(first.split()):
        lw = w.lower().strip(",\"'")
        if (i >= 2 and lw in _CUT_SOON) or (i >= 4 and (lw in _CUT_LATER or lw.endswith("ing"))):
            break
        out.append(w.strip(",\"'"))
        if len(out) >= 7:
            break
    while len(out) > 1 and out[-1].lower() in _TRAIL:
        out.pop()
    if not out:
        return "a job"
    v = out[0]
    if v.isalpha() and v.lower() not in _NOT_VERB and not v.lower().endswith("ing") and \
            (v.islower() or v[1:].islower()):
        out[0] = gerund(v.lower())
    return " ".join(out)


def _name(r: dict) -> str:
    return (r.get("label") or "a job") + (" on your Mac" if r.get("where") == "mac" else "")


def describe_jobs(records: list, now: float | None = None) -> str:
    """One short line the listener can hear: "Two jobs running: hiding the game overlay, about four
    minutes in; checking the Stripe totals, just started." """
    now = time.time() if now is None else now
    running = sorted((r for r in records if r["status"] == "running"), key=lambda r: r.get("started") or now)
    queued = sorted((r for r in records if r["status"] == "queued"), key=lambda r: r.get("created") or now)
    parts = []
    if running:
        n = len(running)
        parts.append(f"{cap(words(n))} job{'s' if n != 1 else ''} running: "
                     + "; ".join(f"{_name(r)}, " + (MAC_WAITING if r.get("progress") == MAC_WAITING
                                                     else since_phrase(now - (r.get('started') or now)))
                                 for r in running) + ".")
    if queued:
        n = len(queued)
        lead = f"{cap(words(n))} more waiting: " if running else f"{cap(words(n))} job{'s' if n != 1 else ''} waiting: "
        parts.append(lead + "; ".join(_name(r) + (f", {LIMIT_WAITING}" if r.get("progress") == LIMIT_WAITING else "")
                                      for r in queued) + ".")
    if not parts:
        ended = [r for r in records if r["status"] in FINAL and r.get("ended")]
        if ended:
            last = max(ended, key=lambda r: r["ended"])
            how = {"done": "finished", "failed": "stopped short", "stopped": "was stopped"}[last["status"]]
            parts.append(f"No jobs running. The last one, {_name(last)}, {how} {ago_phrase(now - last['ended'])}.")
        else:
            parts.append("No jobs running.")
    return " ".join(parts)


def failure_line(label: str, error: str) -> str:
    """What is said for a job that didn't finish. The error itself stays in the job list."""
    lab = cap(label or "that job")
    code = (error or "").split(":", 1)[0]
    return {
        "restart": f"{lab} didn't finish: I was restarted while it was running.",
        "timeout": f"{lab} ran past {words(round(JOB_HOURS))} hours, so I stopped it.",
        "auth": f"{lab} couldn't run, because I couldn't sign in.",
        "limit": f"{lab} stopped partway: I've hit the usage limit.",
        "no_folder": f"{lab} couldn't start, because its folder isn't on your Mac.",
        "unreachable": f"{lab} couldn't start: your Mac didn't answer for {words(round(MAC_WAIT_HOURS))} hours.",
        "no_word": f"{lab} on your Mac never reported back, so I've stopped waiting on it.",
    }.get(code, f"{lab} stopped before it finished.")
