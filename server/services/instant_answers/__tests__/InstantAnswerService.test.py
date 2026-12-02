#!/usr/bin/env python3
"""InstantAnswerService.py's test: its cases, against a fixed clock and weather. Run it by path:

    python3 services/instant_answers/__tests__/InstantAnswerService.test.py
"""
import json
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/

from utils.instant_answers.instantAnswerHelpers import HOME, spoken

# --- cases -------------------------------------------------------------------------

def _at(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=HOME).timestamp()


NOW = _at(2026, 11, 12, 20, 44)          # a Thursday evening, after sunset
MORNING = _at(2026, 11, 12, 9, 5)        # the same day, before the high and before sunset
CLOCKS = {"evening": NOW, "morning": MORNING, "six": _at(2026, 11, 12, 18, 50), "noon": _at(2026, 11, 12, 12, 0),
          "midnight": _at(2026, 11, 13, 0, 0), "seven": _at(2026, 11, 12, 7, 0), "five past": _at(2026, 11, 12, 7, 5),
          "christmas": _at(2026, 12, 25, 10, 0), "boxing day": _at(2026, 12, 26, 10, 0),
          "july": _at(2026, 7, 3, 10, 0)}


def _fixture(now: float, age: float = 300) -> dict:
    """A live.json as LivePictureService.py writes it, read `age` seconds before `now`."""
    at = now - age
    day = datetime.fromtimestamp(now, HOME).replace(minute=0, second=0, microsecond=0)
    hours = [{"at": (day + timedelta(hours=k)).timestamp(), "temp_f": 70 - k, "rain_chance": 10 + 5 * (k % 3),
              "desc": "partly cloudy"} for k in range(0, 30)]
    return {"at": at,
            "weather": {"at": at, "place": "Houston", "date": datetime.fromtimestamp(now, HOME).date().isoformat(),
                        "now": {"temp_f": 72.4, "feels_f": 74, "desc": "Partly cloudy", "wind_mph": 8, "humidity": 60},
                        "today": {"high_f": 78, "low_f": 61, "rain_chance": 20, "desc": "partly cloudy"},
                        "tomorrow": {"high_f": 81.6, "low_f": 64, "rain_chance": 70, "desc": "thunderstorms"},
                        "sunrise": "6:52 AM", "sunset": "5:24 PM",
                        "sunrise_tomorrow": "6:53 AM", "sunset_tomorrow": "5:23 PM", "hours": hours},
            "truck": {"at": at}, "calendar": {"at": at}, "presence": {"at": at}}


# (what he said, the kind, the line said, and for a timer its seconds and ringing line).
# Each is answered at NOW unless a clock is named, against _fixture(NOW) unless the data is
# named: "stale" (read 25 minutes ago), "hot" (feels much hotter), "raining", "springfield" (the
# forecast's town is not the one he names), "yesterday" (read before midnight), "none" (no file).
CASES = [
    # the time
    ("What time is it?", "time", "It's eight forty-four."),
    ("Sunday, what time is it?", "time", "It's eight forty-four."),
    ("Sunday. What time is it?", "time", "It's eight forty-four."),
    ("Hey Sunday, what's the time?", "time", "It's eight forty-four."),
    ("Sunday Sunday, what time is it?", "time", "It's eight forty-four."),
    ("What time is it, Sunday?", "time", "It's eight forty-four."),
    ("Can you tell me what time it is?", "time", "It's eight forty-four."),
    ("Got the time?", "time", "It's eight forty-four."),
    ("Time is it?", "time", "It's eight forty-four."),
    ("What time is it right now", "time", "It's eight forty-four."),
    ("What time is it?", "time", "It's six fifty.", {"clock": "six"}),
    ("What time is it?", "time", "It's noon.", {"clock": "noon"}),
    ("What time is it?", "time", "It's midnight.", {"clock": "midnight"}),
    ("What time is it?", "time", "It's seven o'clock.", {"clock": "seven"}),
    ("What time is it?", "time", "It's seven oh five.", {"clock": "five past"}),
    ("What time is it in Tokyo?", "time", "It's eleven forty-four a.m. on Friday in Tokyo."),
    ("What time is it in London right now?", "time", "It's two forty-four a.m. on Friday in London."),
    ("What time is it in New York?", "time", "It's nine forty-four p.m. in New York."),
    ("What time is it in Houston?", "time", "It's eight forty-four in Houston."),
    ("What time is it on the West Coast?", "time", "It's six forty-four p.m. on the West Coast."),
    # the date
    ("What day is it?", "date", "It's Thursday, November twelfth."),
    ("What day is it today?", "date", "It's Thursday, November twelfth."),
    ("What's the date today?", "date", "It's Thursday, November twelfth."),
    ("What's today's date?", "date", "It's Thursday, November twelfth."),
    ("What day of the week is it today?", "date", "It's Thursday."),
    ("What year is it?", "date", "It's twenty twenty-six."),
    ("Is today Friday?", "date", "No, it's Thursday."),
    ("Is it Thursday?", "date", "Yes, it's Thursday."),
    ("What day is it tomorrow?", "date", "Tomorrow is Friday, November thirteenth."),
    ("What's tomorrow's date?", "date", "Tomorrow is Friday, November thirteenth."),
    ("What day of the week is Christmas this year?", "date", "Christmas is on a Friday this year."),
    ("What day is Christmas on next year?", "date", "Christmas is on a Saturday next year."),
    ("What day of the week is Halloween this year?", "date", "Halloween was on a Saturday this year."),
    ("How many days until Thanksgiving?", "date", "Fourteen days until Thanksgiving."),
    ("How many days until Christmas?", "date", "Forty-three days until Christmas."),
    ("How many days till New Year's?", "date", "Fifty days until New Year's Day."),
    ("How many days until July 4th?", "date", "Two hundred thirty-four days until the Fourth of July."),
    ("How many days until the Fourth of July?", "date", "The Fourth of July is tomorrow.", {"clock": "july"}),
    ("How many days until Halloween?", "date", "Three hundred fifty-three days until Halloween."),
    ("How many days until Valentine's Day?", "date", "Ninety-four days until Valentine's Day."),
    ("How many days until Christmas?", "date", "Christmas is today.", {"clock": "christmas"}),
    ("How many days until Christmas?", "date", "Three hundred sixty-four days until Christmas.",
     {"clock": "boxing day"}),
    ("When is Thanksgiving this year?", "date", "Thanksgiving is Thursday, November twenty-sixth."),
    ("When is Thanksgiving next year?", "date", "Thanksgiving next year is Thursday, November twenty-fifth."),
    ("When is Easter?", "date", "Easter next year is Sunday, March twenty-eighth."),
    ("When is Mother's Day?", "date", "Mother's Day next year is Sunday, May ninth."),
    ("How many days until December 25th?", "date", "Forty-three days until December twenty-fifth."),
    ("What day of the week is December twenty fifth?", "date", "December twenty-fifth is on a Friday this year."),
    ("How many days until Saturday?", "date", "Two days until Saturday."),
    # arithmetic
    ("What's two plus two?", "math", "Four."),
    ("Sunday, what is two plus two?", "math", "Four."),
    ("What's seventeen times three?", "math", "Fifty-one."),
    ("What's the square root of five hundred?", "math", "About twenty-two point three six."),
    ("What's fifteen percent of eighty?", "math", "Twelve."),
    ("What's 20% of 45?", "math", "Nine."),
    ("What's a hundred and twenty divided by seven?", "math", "About seventeen point one four."),
    ("What is 7 divided by 2", "math", "Three point five."),
    ("What's 2 to the 10th power?", "math", "One thousand twenty-four."),
    ("What is two to the power of ten?", "math", "One thousand twenty-four."),
    ("What's nine squared?", "math", "Eighty-one."),
    ("What's three cubed?", "math", "Twenty-seven."),
    ("What's the square root of 144?", "math", "Twelve."),
    ("What's 2 plus the square root of 9?", "math", "Five."),
    ("What is 2 to the 3rd?", "math", "Eight."),
    ("What's 1,250 times 4?", "math", "Five thousand."),
    ("What's 5 - 8?", "math", "Negative three."),
    ("What's ten minus twelve?", "math", "Negative two."),
    ("What's 2 + 3 * 4?", "math", "Fourteen."),
    ("What's one divided by three?", "math", "About zero point three three."),
    ("What is 3.5 times 2", "math", "Seven."),
    ("What is twelve multiplied by twelve?", "math", "One hundred forty-four."),
    ("What's 1000 divided by 7?", "math", "About one hundred forty-two point eight six."),
    ("What's 100000 divided by 7?", "math", "About fourteen thousand two hundred eighty-six."),
    ("What's ten over four?", "math", "Two point five."),
    # units
    ("How many ounces in a cup?", "convert", "Eight fluid ounces."),
    ("How many ounces are in a pound?", "convert", "Sixteen ounces."),
    ("How many feet in a mile?", "convert", "Five thousand two hundred eighty feet."),
    ("How many tablespoons in a quarter cup?", "convert", "Four tablespoons."),
    ("How many teaspoons are in a tablespoon?", "convert", "Three teaspoons."),
    ("How many cups in a gallon?", "convert", "Sixteen cups."),
    ("How many cups is a quart?", "convert", "Four cups."),
    ("How many tablespoons in half a cup?", "convert", "Eight tablespoons."),
    ("How many grams in a pound?", "convert", "About four hundred fifty-four grams."),
    ("How many milliliters in a cup?", "convert", "About two hundred thirty-seven milliliters."),
    ("How many centimeters in an inch?", "convert", "Two point five four centimeters."),
    ("How many seconds in a day?", "convert", "Eighty-six thousand four hundred seconds."),
    ("Convert seventy degrees Fahrenheit to Celsius.", "convert",
     "Seventy degrees Fahrenheit is about twenty-one point one degrees Celsius."),
    ("What's 100 Celsius in Fahrenheit?", "convert",
     "One hundred degrees Celsius is two hundred twelve degrees Fahrenheit."),
    ("What is 350 degrees in Celsius?", "convert",
     "Three hundred fifty degrees Fahrenheit is about one hundred seventy-six point seven degrees Celsius."),
    ("What's minus forty Celsius in Fahrenheit?", "convert",
     "Negative forty degrees Celsius is negative forty degrees Fahrenheit."),
    ("What's 32 F in C?", "convert", "Thirty-two degrees Fahrenheit is zero degrees Celsius."),
    ("Convert 5 miles to kilometers", "convert", "Five miles is about eight point zero five kilometers."),
    ("What's 10 kilograms in pounds?", "convert", "Ten kilograms is about twenty-two pounds."),
    ("How many cups is 3 pints?", "convert", "Six cups."),
    ("2 liters is how many cups?", "convert", "Two liters is about eight point four five cups."),
    # the weather
    ("What's the weather like in Houston right now?", "weather", "It's seventy-two degrees and partly cloudy."),
    ("What's the weather in Springfield?", "weather", "It's seventy-two degrees and partly cloudy.", {"data": "springfield"}),
    ("What's the weather in Houston?", "weather", "It's seventy-two degrees and partly cloudy.", {"data": "springfield"}),
    ("Is it going to rain today?", None, None, {"data": "yesterday"}),
    ("What's the temperature?", "weather", "It's seventy-two degrees.", {"data": "yesterday"}),
    ("What's the weather?", "weather", "It's seventy-two degrees and partly cloudy."),
    ("What's the weather?", "weather", "It's seventy-two degrees and partly cloudy. The high today is seventy-eight.",
     {"clock": "morning"}),
    ("What's the temperature outside?", "weather", "It's seventy-two degrees."),
    ("How hot is it outside?", "weather", "It's seventy-two degrees."),
    ("How cold is it?", "weather", "It's ninety-one degrees, but it feels like one hundred two.", {"data": "hot"}),
    ("What's the weather going to be like tomorrow?", "weather",
     "Thunderstorms tomorrow, with a high of eighty-two and a low of sixty-four. There's a seventy percent chance of "
     "rain."),
    ("What's the weather today?", "weather",
     "Partly cloudy today, with a high of seventy-eight and a low of sixty-one. There's a twenty percent chance of "
     "rain."),
    ("What's the high tomorrow?", "weather", "Tomorrow's high is eighty-two, and the low is sixty-four."),
    ("Is it going to rain today?", "weather", "Probably not, just a twenty percent chance today."),
    ("Is it going to rain tomorrow?", "weather", "Probably, there's a seventy percent chance of rain tomorrow."),
    ("Is it gonna rain today?", "weather", "Yes, there's light rain right now.", {"data": "raining"}),
    ("Is it raining?", "weather", "No, it's partly cloudy right now."),
    ("What time is sunset?", "weather", "Sunset was at five twenty-four."),
    ("What time is sunset?", "weather", "Sunset is at five twenty-four.", {"clock": "morning"}),
    ("What time is sunset tomorrow?", "weather", "Sunset tomorrow is at five twenty-three."),
    ("What time is sunrise?", "weather", "Sunrise tomorrow is at six fifty-three."),
    ("When does the sun come up tomorrow?", "weather", "Sunrise tomorrow is at six fifty-three."),
    # timers
    ("Set a timer for 5 minutes", "timer", "Five-minute timer started.",
     {"timer": (300, "Your five-minute timer is done.")}),
    ("Sunday, set a timer for five minutes.", "timer", "Five-minute timer started.",
     {"timer": (300, "Your five-minute timer is done.")}),
    ("Timer for 30 seconds", "timer", "Thirty-second timer started.",
     {"timer": (30, "Your thirty-second timer is done.")}),
    ("Set a 10 minute timer", "timer", "Ten-minute timer started.", {"timer": (600, "Your ten-minute timer is done.")}),
    ("Set a 10-minute timer.", "timer", "Ten-minute timer started.",
     {"timer": (600, "Your ten-minute timer is done.")}),
    ("Set a timer for an hour and a half", "timer", "Timer started for an hour and a half.",
     {"timer": (5400, "Your timer for an hour and a half is done.")}),
    ("Set a timer for one hour and twenty minutes", "timer", "Timer started for one hour and twenty minutes.",
     {"timer": (4800, "Your timer for one hour and twenty minutes is done.")}),
    ("Set a timer for two and a half minutes", "timer", "Timer started for two and a half minutes.",
     {"timer": (150, "Your timer for two and a half minutes is done.")}),
    ("Set a timer for half an hour", "timer", "Thirty-minute timer started.",
     {"timer": (1800, "Your thirty-minute timer is done.")}),
    ("Start a timer for 90 seconds", "timer", "Ninety-second timer started.",
     {"timer": (90, "Your ninety-second timer is done.")}),
    ("Set a pasta timer for 12 minutes", "timer", "Twelve-minute pasta timer started.",
     {"timer": (720, "Your pasta timer is done.")}),
    ("Set a timer for ten minutes for the eggs", "timer", "Ten-minute eggs timer started.",
     {"timer": (600, "Your eggs timer is done.")}),
    ("Can you set a timer for 2 hours please", "timer", "Two-hour timer started.",
     {"timer": (7200, "Your two-hour timer is done.")}),
    ("Cancel the timer", "cancel_timer", "Timer canceled."),
    ("Stop the timer.", "cancel_timer", "Timer canceled."),
    ("Cancel my timers", "cancel_timer", "Timers canceled."),
    ("Cancel all timers", "cancel_timer", "Timers canceled."),
    ("Turn off the timer", "cancel_timer", "Timer canceled."),
    ("Cancel the pasta timer", "cancel_timer", "Pasta timer canceled."),
    ("Turn the timer off", "cancel_timer", "Timer canceled."),
    ("Set a new timer for 5 minutes", "timer", "Five-minute timer started.",
     {"timer": (300, "Your five-minute timer is done.")}),

    # Near misses: each must go to the model.
    ("What time is the meeting?", None, None),
    ("What time does Target close?", None, None),
    ("What time is it in Tokyo and London?", None, None),
    ("What time is it in Georgia?", None, None),
    ("What time is it there?", None, None),
    ("What time is it in Paris, Texas?", None, None),
    ("I was just thinking about how late it is, what time is it?", None, None),
    ("So I told him what time is it supposed to start and he didn't know", None, None),
    ("What time is it? Also what's the weather?", None, None),
    ("Set up a meeting at 11 AM with Hillside on my Apple calendar", None, None),
    ("What day is my dentist appointment?", None, None),
    ("How many days until my birthday?", None, None),
    ("How many days until Thursday?", None, None),
    ("What's on my calendar today?", None, None),
    ("When is the next Astros game?", None, None),
    ("Add two plus two to my notes", None, None),
    ("What's two plus?", None, None),
    ("1/4", None, None),
    ("What's five?", None, None),
    ("What's 10 divided by 0?", None, None),
    ("What's the square root of negative four?", None, None),
    ("What's 15 percent?", None, None),
    ("What's the square root of 3 squared plus 4 squared?", None, None),
    ("What's 15 percent of 80 plus 5?", None, None),
    ("What's 20 percent tip on 45 dollars?", None, None),
    ("What is two plus two plus my age?", None, None),
    ("What's 9 to the power of 99?", None, None),
    ("How many cups of flour in a pound?", None, None),
    ("How many grams in a cup?", None, None),
    ("How many ounces in an ounce?", None, None),
    ("How many miles to Dallas?", None, None),
    ("How many people live in Houston?", None, None),
    ("Convert 5 miles to Celsius", None, None),
    ("What's the weather on Mars?", None, None),
    ("What's the weather in Paris?", None, None),
    ("What's the weather like this weekend?", None, None),
    ("What's the weather going to be like tonight?", None, None),
    ("What will the weather be like at my mom's house tomorrow?", None, None),
    ("What's the weather?", None, None, {"data": "stale"}),
    ("What's the weather?", None, None, {"data": "none"}),
    ("Is it going to rain?", None, None, {"data": "stale"}),
    ("What time is sunset in Houston tomorrow, and what will the weather be like then?", None, None),
    ("Is it going to rain in Seattle tomorrow?", None, None),
    ("How hot is the sun?", None, None),
    ("Remind me in 5 minutes", None, None),
    ("Remind me in five minutes to check the oven", None, None),
    ("Set a timer", None, None),
    ("Set a timer for 5", None, None),
    ("Set a timer for 5 PM", None, None),
    ("Set a timer for 30 hours", None, None),
    ("How much time is left on the timer?", None, None),
    ("Is the timer done?", None, None),
    ("Set an alarm for seven", None, None),
    ("Set a pizza timer", None, None),
    ("Set a timer for 5 minutes to check the oven", None, None),
    ("Cancel the five minute timer", None, None),
    ("Turn the timer", None, None),
    ("Set a timer for 5 minutes and then text Alex", None, None),
    ("Stop", None, None),
    ("Cancel my meeting", None, None),
    ("Monday, what's the weather?", None, None),
    ("Is it Friday yet?", None, None),
    ("Sunday", None, None),
    ("", None, None),
]


def _data_for(tmp: Path, now: float, which: str | None) -> Path:
    d = tmp / f"{which or 'fresh'}-{int(now)}"
    if d.exists() or which == "none":
        return d
    d.mkdir(parents=True)
    live = _fixture(now, age=25 * 60 if which == "stale" else 300)
    if which == "hot":
        live["weather"]["now"].update(temp_f=91, feels_f=102, desc="sunny")
    if which == "raining":
        live["weather"]["now"]["desc"] = "Light rain"
    if which == "springfield":
        live["weather"]["place"] = "Springfield"
    if which == "yesterday":
        live["weather"]["date"] = (datetime.fromtimestamp(now, HOME).date() - timedelta(days=1)).isoformat()
    (d / "live.json").write_text(json.dumps(live))
    return d


def _talk_cases(instant) -> tuple:
    """about_talk() on a made-up conversation: (failures, cases, cases it answers)."""
    now = 1_800_000_000.0
    rows = [(now - 900, "user", "What's the weather tomorrow?"), (now - 899, "assistant", "Overcast, a high of seventy-four."),
            (now - 120, "user", "Who wrote Pride and Prejudice?"), (now - 118, "assistant", "Jane Austen."),
            (now - 5, "user", "What did you just say?")]
    cases = [
        ("What did you just say?", rows, "Jane Austen."),
        ("Sorry, say that again.", rows + [(now - 3, "said", "Your timer is done.")], "Your timer is done."),
        ("Can you repeat that?", rows[:2], "I haven't said anything in the last ten minutes."),
        ("What did you say?", [(now - 60, "late", "the deploys -> Both deploys went out.")], "Both deploys went out."),
        ("What did you say?", [(now - 60, "assistant", "Six minutes. [interrupted]")], "Six minutes."),
        ("Did you get my last message?", rows[:4] + [(now - 1, "user", "Did you get my last message?")],
         "Yes. The last one I got from you was: Who wrote Pride and Prejudice?"),
        ("Did you get my last message?", [(now - 2000, "user", "Is it raining?"), (now - 1999, "assistant", "No.")],
         "Nothing from you has come through in the last half hour."),
        ("What did you say about the truck?", rows, None),
        ("What did he say?", rows, None),
        ("Did you get my last email?", rows, None),
    ]
    bad = 0
    for heard, given, want in cases:
        got = instant.about_talk(heard, given, now=now)
        said = got and got.get("say")
        if said != want or (said and spoken.form(said) != said):
            bad += 1
            print(f"FAIL  talk {heard!r}: {said!r} != {want!r}")
    return bad, len(cases), sum(1 for c in cases if c[2])


def selftest(instant) -> int:
    bad, times = 0, []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for case in CASES:
            heard, kind, line = case[:3]
            opts = case[3] if len(case) > 3 else {}
            now = CLOCKS[opts.get("clock", "evening")]
            data = _data_for(tmp, now, opts.get("data"))
            start = time.perf_counter()
            got = instant.answer(heard, now=now, data_dir=data)
            times.append(time.perf_counter() - start)
            problems = []
            if kind is None:
                if got is not None:
                    problems.append(f"wanted None, got {got}")
            elif got is None:
                problems.append("got None")
            else:
                if got.get("kind") != kind:
                    problems.append(f"kind {got.get('kind')!r}, wanted {kind!r}")
                if got.get("say") != line:
                    problems.append(f"said {got.get('say')!r}\n        wanted {line!r}")
                elif spoken.form(line) != line:
                    problems.append(f"SpokenFormUtility.py would change it to {spoken.form(line)!r}")
                if "timer" in opts:
                    want = {"seconds": opts["timer"][0], "line": opts["timer"][1]}
                    have = {k: got.get("timer", {}).get(k) for k in want}
                    if have != want:
                        problems.append(f"timer {have}, wanted {want}")
                if kind == "cancel_timer" and got.get("cancel_timers") is not True:
                    problems.append("no cancel_timers")
            if problems:
                bad += 1
                print(f"FAIL  {heard!r}: " + "; ".join(problems))
    talk_bad, talk_total, talk_answered = _talk_cases(instant)
    bad += talk_bad
    total = len(CASES) + talk_total
    positives = sum(1 for c in CASES if c[1]) + talk_answered
    times.sort()
    print(f"{total - bad}/{total} cases pass ({positives} answered, {total - positives} left to the model); "
          f"answer() median {times[len(times) // 2] * 1000:.3f} ms, slowest {times[-1] * 1000:.3f} ms")
    return 1 if bad else 0


if __name__ == "__main__":
    from services.instant_answers import InstantAnswerService as instant
    sys.exit(selftest(instant))
