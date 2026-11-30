#!/usr/bin/env python3
"""Changing routines from the app (routines.py): edit a crontab routine's schedule and words, delete
one, make a new one with Claude's instructions in it, and refuse what must not change. Runs on a
temporary home and a stand-in crontab, so the real crontab is never touched."""
import json
import os
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update(HOME=str(tmp), VOICE_DATA=str(tmp / "data"), ROUTINES_TEST_CRONTAB=str(tmp / "crontab"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import routines as R  # noqa: E402

CRON = """SHELL=/bin/bash

# The speech audit. Hourly check of the log for repeats.
17 * * * *  /home/sunday/bin/speech-audit-run.sh

# The pair. Shared by two lines.
0 3 * * *  /home/sunday/bin/pair-one.sh
0 4 * * *  /home/sunday/bin/pair-two.sh

# The voice autodeploy. Every few minutes.
*/5 * * * *  /home/sunday/bin/voice-autodeploy.sh

# The last one. Keeps the end.
5 5 * * 0  /home/sunday/bin/last-one.sh
"""
(tmp / "crontab").write_text(CRON)
fails = []


def check(what, ok):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def refused(fn, *a, **k):
    try:
        fn(*a, **k)
    except R.Refused as e:
        return str(e)
    return None


keys = [e["key"] for e in R._keyed(CRON)]
check("ids as the list shows them", keys == ["speech-audit", "pair-one", "pair-two", "voice-autodeploy", "last-one"])

R.edit_routine("speech-audit", cron="30 7 * * 1-5", name="Speech check", about="Looks for repeats every weekday morning.")
t = (tmp / "crontab").read_text()
check("schedule and words changed in place",
      "30 7 * * 1-5  /home/sunday/bin/speech-audit-run.sh" in t and "# Speech check. Looks for repeats every weekday morning." in t
      and "Hourly check" not in t and "# The pair." in t)
row = next(r for r in R.cron_routines() if r["id"] == "core:speech-audit")
check("the list reads the change", row["name"] == "Speech check" and row["schedule"] == "Weekdays at 7:30 AM")
check("a bad schedule is refused", refused(R.edit_routine, "speech-audit", cron="61 * * * *") and refused(R.edit_routine, "speech-audit", cron="@daily"))
check("a shared description is not rewritten", refused(R.edit_routine, "pair-one", name="X") is not None)
check("a shared one's schedule can change", R.edit_routine("pair-two", cron="0 6 * * *") != "")
check("the protected deploy is refused", refused(R.delete_routine, "voice-autodeploy") and refused(R.edit_routine, "voice-autodeploy", cron="0 0 * * *"))
check("an unknown routine is refused", refused(R.delete_routine, "nope") is not None)

R.delete_routine("pair-one")
t = (tmp / "crontab").read_text()
check("delete takes the line and keeps the shared comment", "pair-one" not in t and "# The pair." in t and "pair-two.sh" in t)
R.delete_routine("last-one")
t = (tmp / "crontab").read_text()
check("delete takes an own comment with its line", "last-one" not in t and "Keeps the end" not in t and "\n\n\n" not in t)

rid = R.create_routine("Water the plants reminder", "Tells him to water the plants.", "0 18 * * 0", "Send Trenton a reminder to water the plants.")
t = (tmp / "crontab").read_text()
row = next(r for r in R.cron_routines() if r["id"] == rid)
check("a new routine is in the crontab and the list", rid == "core:water-the-plants-reminder" and "0 18 * * 0  flock" in t
      and row["name"] == "Water the plants reminder" and row["schedule"] == "Sundays at 6 PM")
script = tmp / "ai-routines/water-the-plants-reminder.sh"
check("its script and record exist", script.exists() and os.access(script, os.X_OK)
      and json.loads((tmp / "ai-routines/water-the-plants-reminder.json").read_text())["prompt"].startswith("Send"))
R.edit_routine("water-the-plants-reminder", prompt="Remind him to water the plants and the herbs.")
check("its prompt can be rewritten", "herbs" in (tmp / "ai-routines/water-the-plants-reminder.json").read_text())
R.edit_routine("speech-audit", prompt=None, cron="0 * * * *")
check("another routine's prompt can't", refused(R.edit_routine, "speech-audit", prompt="x") is not None)
R.delete_routine("water-the-plants-reminder")
check("deleting it removes its files", not script.exists() and "water-the-plants" not in (tmp / "crontab").read_text())
check("every change kept the old crontab", len(list((tmp / "data/crontab-backups").glob("*.txt"))) >= 5)

# chat: the model's JSON becomes a change only when it carries an action
R._ask_model = lambda prompt, timeout=150: json.dumps({"reply": "Moved it to 9.", "action": {"edit": {"cron": "0 9 * * *"}}})
got = R.chat("core:speech-audit", "make it 9 every day")
check("chat applies an edit", got["changed"] and "0 9 * * *  /home/sunday/bin/speech-audit-run.sh" in (tmp / "crontab").read_text()
      and [m["role"] for m in got["thread"]] == ["user", "assistant"])
R._ask_model = lambda prompt, timeout=150: 'Sure! {"reply": "Which days?", "action": null}'
check("chat without an action changes nothing", not R.chat("core:speech-audit", "change it")["changed"])
R._ask_model = lambda prompt, timeout=150: json.dumps({"reply": "Made it.", "action": {"create": {
    "name": "Tire check", "about": "Reads the tire pressures.", "cron": "0 8 * * 1", "prompt": "Check the truck's tires."}}})
got = R.chat("new", "check my tires Mondays at 8")
check("chat makes a new routine and clears the thread", got["changed"] and got["id"] == "core:tire-check" and R.chat_thread("new") == [])
R._ask_model = lambda prompt, timeout=150: json.dumps({"reply": "Done.", "action": {"edit": {"cron": "bad"}}})
got = R.chat("core:speech-audit", "break it")
check("a refused change is told, not made", not got["changed"] and "couldn't make the change" in got["reply"])
check("a timer or cloud routine can't be chatted about", refused(R.chat, "cloud:x", "hi") is not None)
sys.exit(1 if fails else 0)
