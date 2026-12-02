#!/usr/bin/env python3
"""Sunday's stopwatch: how long the answer path takes, question by question.

It asks the answer path as text and with no sound (GET /ask?text=..&timing=1 on the voice
server, which answers only on localhost) each of the read-only questions in
fixtures/latency_questions.txt, one at a time, and keeps how long each took. /ask says nothing,
shows nothing and writes nothing into the conversation, and none of the questions sends, buys,
deletes, changes or starts anything.

A server that times itself returns a "timing" object ({"first_line_s", "answer_s", "steps",
"first_line"}); it is kept as reported. One that does not is timed from outside, and then the
first line and the whole answer are both the wall time.

Run it on the Pi, beside the server:

    python3 selftest_latency.py run --port 8794 --label baseline --out ~/latency/baseline.json
    python3 selftest_latency.py run --port 8794 --label try --only weather --limit 2
    python3 selftest_latency.py run --port 8794 --label baseline --resume      # after a stop

    python3 selftest_latency.py report ~/latency/baseline.json
    python3 selftest_latency.py report ~/latency/baseline.json ~/latency/after.json
    python3 selftest_latency.py report ~/latency/after.json --check \\
        --max-first-line 2.5 --max-answer 'instant=4,weather=8,*=12'

The estimated first useful sound is end_wait + stt + first_line_s + tts: --end-wait (the
silence the ear waits before it calls the question over, default 1.8 s) and --tts (the first
audio out of the voice, default 0.3 s) are flags, and stt is the median "heard (N ms to text)"
in ~/voice-assistant/voice.log (read only; --stt overrides it).

--check turns the report into a gate on the last file given: it exits 1 when any category's
p90 misses its threshold, or when more questions errored than --max-errors (default 0).
A threshold is one number for every category and the overall row ("2.5"), or per category
("instant=1.5,weather=3,*=4,overall=3"): "*" is any category not named, and the overall row is
held to a threshold only when it is given as a bare number or as overall=.

Percentiles interpolate between neighbours (numpy's default). Questions that errored or timed
out are left out of the percentiles and counted in the err column instead; they still show in
the slowest list, at the time they took to fail.
"""
import argparse
import json
import pathlib
import re
import socket
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from util import write_json

HERE = pathlib.Path(__file__).resolve().parent
QUESTIONS = HERE / "fixtures" / "latency_questions.txt"
VOICE_LOG = pathlib.Path.home() / "voice-assistant" / "voice.log"
STT_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d).*?heard \((-?\d+) ms to text\)")
CLIENT_TIMEOUT_S = 90


# ---------------------------------------------------------------- questions and results

def find_questions(given: str | None) -> pathlib.Path:
    if given:
        return pathlib.Path(given).expanduser()
    if QUESTIONS.exists():
        return QUESTIONS
    sys.exit(f"no questions file at {QUESTIONS} (pass --questions)")


def load_questions(path: pathlib.Path) -> list[tuple[str, str]]:
    """(category, question) pairs from a "category<TAB>question" file; blank and # lines skipped."""
    out = []
    for i, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if "\t" not in line:
            sys.exit(f"{path}:{i}: no tab between the category and the question")
        cat, q = line.split("\t", 1)
        out.append((cat.strip(), q.strip()))
    return out


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def save(path: pathlib.Path, doc: dict):
    """Written whole to a temporary file and moved over, so a stop mid-write loses nothing."""
    doc["updated"] = now_iso()
    write_json(path, doc, indent=1, ensure_ascii=False)


def load(path: pathlib.Path) -> dict:
    doc = json.loads(pathlib.Path(path).expanduser().read_text())
    if not isinstance(doc, dict) or not isinstance(doc.get("results"), list):
        sys.exit(f"{path}: not a selftest_latency results file")
    return doc


# ---------------------------------------------------------------- one question

def ask(host: str, port: int, text: str, timeout: float) -> dict:
    """GET /ask for one question: the wall time and the parsed reply, or what went wrong."""
    url = f"http://{host}:{port}/ask?" + urllib.parse.urlencode({"text": text, "timing": "1"})
    t0 = time.monotonic()
    status, body, error = None, None, None
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            status, raw = r.status, r.read()
        try:
            body = json.loads(raw)
        except ValueError:
            error = f"reply is not JSON: {raw[:200]!r}"
    except urllib.error.HTTPError as e:
        status, error = e.code, f"HTTP {e.code} {e.reason}"
    except urllib.error.URLError as e:
        timed_out = isinstance(e.reason, (socket.timeout, TimeoutError))
        error = f"client timeout after {timeout:g} s" if timed_out else f"cannot reach the server: {e.reason}"
    except (socket.timeout, TimeoutError):
        error = f"client timeout after {timeout:g} s"
    except OSError as e:
        error = f"{type(e).__name__}: {e}"
    wall = time.monotonic() - t0
    if body is not None and not isinstance(body, dict):
        error, body = f"reply is not an object: {str(body)[:200]}", None
    if body and body.get("error"):
        error = str(body["error"])
    return {"wall_s": round(wall, 3), "http_status": status, "body": body or {}, "error": error}


def record(n: int, cat: str, q: str, got: dict) -> dict:
    body = got["body"]
    timing = body.get("timing") if isinstance(body.get("timing"), dict) else None
    wall = got["wall_s"]

    def num(v):
        try:
            return round(float(v), 3)
        except (TypeError, ValueError):
            return None
    answer = num(timing.get("answer_s")) if timing else None
    first = num(timing.get("first_line_s")) if timing else None
    rec = {
        "n": n, "category": cat, "question": q, "at": now_iso(),
        "wall_s": wall,
        "first_line_s": first if first is not None else (answer if answer is not None else wall),
        "answer_s": answer if answer is not None else wall,
        "timed_by": "server" if first is not None else "wall",
        "timing": timing,
        "http_status": got["http_status"],
        "error": got["error"],
        "heard": body.get("heard"),
        "said": body.get("said", ""),
        "unsaid": body.get("unsaid", ""),
        "canvas": body.get("canvas"),
        "tools": body.get("tools") or [],
    }
    rec["empty"] = not rec["error"] and not str(rec["said"] or "").strip()
    return rec


# ---------------------------------------------------------------- run

def cmd_run(a) -> int:
    qfile = find_questions(a.questions)
    questions = load_questions(qfile)
    if a.only:
        wanted = {c.strip() for c in a.only.split(",")}
        unknown = wanted - {c for c, _ in questions}
        if unknown:
            sys.exit(f"no such category: {', '.join(sorted(unknown))}")
        questions = [(c, q) for c, q in questions if c in wanted]
    if a.limit:
        questions = questions[:a.limit]
    out = pathlib.Path(a.out or f"~/latency/{a.label}.json").expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)

    if out.exists() and not (a.resume or a.overwrite):
        sys.exit(f"{out} exists: pass --resume to carry on with it, or --overwrite to start again")
    if out.exists() and a.resume:
        doc = load(out)
        if a.retry_errors:
            doc["results"] = [r for r in doc["results"] if not r.get("error")]
    else:
        doc = {"label": a.label, "host": socket.gethostname(), "server": f"{a.host}:{a.port}",
               "questions_file": str(qfile), "client_timeout_s": a.timeout, "started": now_iso(),
               "finished": None, "results": []}
    done = {(r["category"], r["question"]) for r in doc["results"]}
    todo = [(i, c, q) for i, (c, q) in enumerate(questions, 1) if (c, q) not in done]
    doc["finished"] = None
    save(out, doc)
    print(f"{now_iso()} {a.label}: {len(todo)} to ask of {len(questions)} "
          f"({len(questions) - len(todo)} already done) -> {out}", flush=True)

    try:
        for k, (n, cat, q) in enumerate(todo, 1):
            rec = record(n, cat, q, ask(a.host, a.port, q, a.timeout))
            doc["results"].append(rec)
            save(out, doc)
            what = f"ERROR {rec['error']}" if rec["error"] else ("(empty answer)" if rec["empty"] else rec["said"])
            tools = f" [{' | '.join(str(t).split(' -> ')[0][:50] for t in rec['tools'])}]" if rec["tools"] else ""
            print(f"[{k:>2}/{len(todo)}] {cat:<9} first {rec['first_line_s']:6.2f}s  answer {rec['answer_s']:6.2f}s  "
                  f"{q}  ->  {' '.join(str(what).split())[:140]}{tools}", flush=True)
            if k < len(todo) and a.pause:
                time.sleep(a.pause)
    except KeyboardInterrupt:
        print("stopped; --resume carries on from here", flush=True)
        return 130
    doc["finished"] = now_iso()
    save(out, doc)
    errors = sum(1 for r in doc["results"] if r.get("error"))
    print(f"{now_iso()} done: {len(doc['results'])} answers, {errors} errors -> {out}", flush=True)
    return 0


# ---------------------------------------------------------------- numbers

def pct(xs: list[float], p: float) -> float | None:
    """The p-th percentile, interpolated between neighbours (numpy's default)."""
    if not xs:
        return None
    s = sorted(xs)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def categories(*docs) -> list[str]:
    seen = []
    for d in docs:
        for r in d["results"]:
            if r["category"] not in seen:
                seen.append(r["category"])
    return seen


def stats(doc: dict, cat: str | None) -> dict:
    rs = [r for r in doc["results"] if cat is None or r["category"] == cat]
    ok = [r for r in rs if not r.get("error")]
    fl = [r["first_line_s"] for r in ok]
    an = [r["answer_s"] for r in ok]
    return {"n": len(rs), "ok": len(ok), "err": len(rs) - len(ok),
            "fl": {"p50": pct(fl, 50), "p90": pct(fl, 90), "max": max(fl) if fl else None},
            "an": {"p50": pct(an, 50), "p90": pct(an, 90), "max": max(an) if an else None}}


def stt_median(path: pathlib.Path, days: float | None) -> tuple[float | None, int, str]:
    """Median seconds from the end of his speech to its text, over the voice log's turns."""
    since = datetime.now() - timedelta(days=days) if days else None
    vals, first, last = [], None, None
    try:
        with open(path, errors="replace") as f:
            for line in f:
                if "ms to text" not in line:
                    continue
                m = STT_LINE.search(line)
                if not m:
                    continue
                ms = int(m.group(2))
                if ms < 0:
                    continue
                if since:
                    try:
                        if datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") < since:
                            continue
                    except ValueError:
                        continue
                vals.append(ms / 1000)
                first = first or m.group(1)[:10]
                last = m.group(1)[:10]
    except OSError as e:
        return None, 0, f"cannot read {path}: {e}"
    if not vals:
        return None, 0, f"no 'heard (N ms to text)' lines in {path}"
    return statistics.median(vals), len(vals), f"median of {len(vals)} turns in {path} ({first} to {last})"


def f2(v) -> str:
    return "-" if v is None else f"{v:.2f}"


def delta(a, b) -> str:
    return "-" if a is None or b is None else f"{b - a:+.2f}"


def table(rows: list[list[str]], left: set | None = None) -> str:
    """Columns padded to line up: those in `left` (default the first) to the left, the rest right."""
    left = {0} if left is None else left
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    out = []
    for r in rows:
        cells = [c.ljust(widths[i]) if i in left else c.rjust(widths[i]) for i, c in enumerate(r)]
        out.append("  ".join(cells).rstrip())
    return "\n".join(out)


def describe(path: str, doc: dict) -> str:
    rs = doc["results"]
    by = {r.get("timed_by", "wall") for r in rs}
    state = "finished" if doc.get("finished") else "NOT FINISHED"
    return (f"{doc.get('label', '?')}: {path} - {len(rs)} questions, {doc.get('started', '?')} to "
            f"{doc.get('finished') or doc.get('updated', '?')} ({state}), server {doc.get('server', '?')}, "
            f"timed by {'/'.join(sorted(by)) or '-'}")


# ---------------------------------------------------------------- report

def _report_times(docs, names, rows_for):
    """First lines and whole answers, by category."""
    for metric, title in (("fl", "first line (s)"), ("an", "whole answer (s)")):
        if len(docs) == 1:
            head = ["category", "n", "err", "p50", "p90", "max"]
        else:
            head = ["category"] + [f"{nm} {c}" for nm in names for c in ("n", "err", "p50", "p90", "max")] + ["d p50", "d p90"]
        rows = [head]
        for cat in rows_for:
            ss = [stats(d, cat) for d in docs]
            row = [cat or "overall"]
            for s in ss:
                row += [str(s["n"]), str(s["err"]), f2(s[metric]["p50"]), f2(s[metric]["p90"]), f2(s[metric]["max"])]
            if len(docs) == 2:
                row += [delta(ss[0][metric]["p50"], ss[1][metric]["p50"]), delta(ss[0][metric]["p90"], ss[1][metric]["p90"])]
            rows.append(row)
        print(title)
        print(table(rows))
        print()


def _report_estimate(a, docs, names, rows_for, stt, stt_note):
    """The wait for the first useful sound, estimated."""
    print(f"estimated first useful sound (s) = end_wait {a.end_wait:.2f} + stt "
          f"{'?' if stt is None else f'{stt:.2f}'} + first line + tts {a.tts:.2f}")
    print(f"  stt: {stt_note}")
    if stt is None:
        print("  (pass --stt <seconds> or --voice-log <path> for the estimate)")
    else:
        fixed = a.end_wait + stt + a.tts
        head = ["category"] + [f"{nm} {c}" for nm in names for c in ("p50", "p90", "max")]
        rows = [head]
        for cat in rows_for:
            row = [cat or "overall"]
            for d in docs:
                s = stats(d, cat)["fl"]
                row += [f2(None if s[k] is None else s[k] + fixed) for k in ("p50", "p90", "max")]
            rows.append(row)
        print(table(rows))
    print()


def _report_slowest(docs, names):
    """The ten slowest answers."""
    last, last_name = docs[-1], names[-1]
    other = {(r["category"], r["question"]): r for r in docs[0]["results"]} if len(docs) == 2 else {}
    slow = sorted(last["results"], key=lambda r: r["answer_s"], reverse=True)[:10]
    print(f"slowest 10 ({last_name}, by whole answer)")
    rows = [["#", "category", "first", "answer"] + ([f"{names[0]} answer"] if other else []) + ["question", "said / error"]]
    for i, r in enumerate(slow, 1):
        what = f"ERROR {r['error']}" if r.get("error") else ("(empty)" if r.get("empty") else r.get("said") or "")
        row = [str(i), r["category"], f2(r["first_line_s"]), f2(r["answer_s"])]
        if other:
            o = other.get((r["category"], r["question"]))
            row.append(f2(o["answer_s"]) if o else "-")
        row += [r["question"], " ".join(str(what).split())[:90]]
        rows.append(row)
    print(table(rows, left={0, 1, len(rows[0]) - 2, len(rows[0]) - 1}))
    print()


def _report_errors(docs, names):
    """What failed or came back empty."""
    for nm, d in zip(names, docs):
        errs = [r for r in d["results"] if r.get("error")]
        empty = [r for r in d["results"] if r.get("empty")]
        print(f"{nm}: {len(errs)} errors, {len(empty)} empty answers")
        for r in errs:
            print(f"  error  {r['category']:<9} {r['wall_s']:6.2f}s  {r['question']}  ->  {r['error'][:160]}")
        for r in empty:
            print(f"  empty  {r['category']:<9} {r['wall_s']:6.2f}s  {r['question']}")
    print()


def cmd_report(a) -> int:
    paths = a.files
    docs = [load(p) for p in paths]
    cats = categories(*docs)
    rows_for = cats + [None]
    names = [d.get("label") or pathlib.Path(p).stem for p, d in zip(paths, docs)]

    if a.stt is not None:
        stt, stt_note = a.stt, "given with --stt"
    else:
        stt, _, stt_note = stt_median(pathlib.Path(a.voice_log).expanduser(), a.stt_days)
    for p, d in zip(paths, docs):
        print(describe(p, d))
    print()

    _report_times(docs, names, rows_for)
    _report_estimate(a, docs, names, rows_for, stt, stt_note)
    steps_report(names, docs)
    _report_slowest(docs, names)
    _report_errors(docs, names)

    if a.check:
        return check(a, names[-1], docs[-1], cats)
    return 0


def steps_report(names: list[str], docs: list[dict]):
    """The median of each step the server timed, where it timed them."""
    keys = []
    for d in docs:
        for r in d["results"]:
            for k in ((r.get("timing") or {}).get("steps") or {}):
                if k not in keys:
                    keys.append(k)
    if not keys:
        return
    rows = [["step (median s)"] + names]
    for k in keys:
        row = [k]
        for d in docs:
            vs = []
            for r in d["results"]:
                v = ((r.get("timing") or {}).get("steps") or {}).get(k)
                if isinstance(v, (int, float)) and not r.get("error"):
                    vs.append(float(v))
            row.append(f"{f2(statistics.median(vs))} (n={len(vs)})" if vs else "-")
        rows.append(row)
    print(table(rows))
    print()


def thresholds(spec: str | None) -> dict:
    out = {}
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "=" in part:
                k, v = part.split("=", 1)
                out[k.strip()] = float(v)
            else:
                out["*"] = out["overall"] = float(part)
        except ValueError:
            sys.exit(f"bad threshold {part!r}: want a number, or category=number")
    return out


def check(a, name: str, doc: dict, cats: list[str]) -> int:
    misses = []
    present = {r["category"] for r in doc["results"]}
    for metric, flag, spec in (("fl", "--max-first-line", a.max_first_line), ("an", "--max-answer", a.max_answer)):
        th = thresholds(spec)
        named = {k for k in th if k not in ("*", "overall")}
        for cat in sorted(named - present):
            misses.append(f"{flag}: category {cat} has no results in {name}")
        for cat in [c for c in cats if c in present] + ["overall"]:
            limit = th.get(cat, th.get("*") if cat != "overall" else None)
            if limit is None:
                continue
            p90 = stats(doc, None if cat == "overall" else cat)[metric]["p90"]
            if p90 is None:
                misses.append(f"{flag}: {cat} has no answered questions")
            elif p90 > limit:
                misses.append(f"{flag}: {cat} p90 {p90:.2f} s > {limit:g} s")
    errs = stats(doc, None)["err"]
    if errs > a.max_errors:
        misses.append(f"--max-errors: {errs} questions errored > {a.max_errors}")
    if not doc.get("finished"):
        misses.append(f"{name} is not finished")
    print(f"check ({name}): {'FAIL' if misses else 'PASS'}")
    for m in misses:
        print(f"  {m}")
    return 1 if misses else 0


# ---------------------------------------------------------------- command line

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Sunday's stopwatch for the answer path (GET /ask).",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="ask every question once, in order, and keep the times")
    r.add_argument("--port", type=int, required=True)
    r.add_argument("--host", default="127.0.0.1")
    r.add_argument("--label", required=True, help="the run's name; the default --out is ~/latency/<label>.json")
    r.add_argument("--out", help="results JSON (written after every question)")
    r.add_argument("--only", help="only these categories (comma-separated)")
    r.add_argument("--limit", type=int, help="only the first N questions (after --only)")
    r.add_argument("--questions", help="category<TAB>question file (default: fixtures/latency_questions.txt)")
    r.add_argument("--resume", action="store_true", help="carry on with --out, skipping questions already in it")
    r.add_argument("--retry-errors", action="store_true", help="with --resume, ask again the ones that errored")
    r.add_argument("--overwrite", action="store_true", help="start --out again from nothing")
    r.add_argument("--timeout", type=float, default=CLIENT_TIMEOUT_S, help="client timeout per question, s (90)")
    r.add_argument("--pause", type=float, default=1.0, help="seconds between questions (1)")

    p = sub.add_parser("report", help="percentiles per category; two files side by side")
    p.add_argument("files", nargs="+", metavar="file", help="one results file, or two to compare (old new)")
    p.add_argument("--end-wait", type=float, default=1.8, help="silence before the question is over, s (1.8)")
    p.add_argument("--tts", type=float, default=0.3, help="time to the first audio of the voice, s (0.3)")
    p.add_argument("--stt", type=float, help="speech-to-text seconds, instead of the voice log's median")
    p.add_argument("--stt-days", type=float, help="only the voice log's last N days for the stt median")
    p.add_argument("--voice-log", default=str(VOICE_LOG), help=f"voice log read for stt ({VOICE_LOG})")
    p.add_argument("--check", action="store_true", help="exit 1 when a p90 misses its threshold (last file)")
    p.add_argument("--max-first-line", help="p90 limit for the first line: N, or cat=N,..,*=N,overall=N")
    p.add_argument("--max-answer", help="p90 limit for the whole answer: N, or cat=N,..,*=N,overall=N")
    p.add_argument("--max-errors", type=int, default=0, help="errors allowed by --check (0)")

    a = ap.parse_args(argv)
    if a.cmd == "report" and len(a.files) > 2:
        ap.error("report takes one file, or two to compare")
    return cmd_run(a) if a.cmd == "run" else cmd_report(a)


if __name__ == "__main__":
    sys.exit(main())
