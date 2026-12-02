#!/usr/bin/env python3
"""SpokenFormUtility.py's test: the tables against their expected outputs. Run it by path:

    python3 utils/spoken_forms/__tests__/SpokenFormUtility.test.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/
from utils.spoken_forms.SpokenFormUtility import (  # noqa: E402
    brief, form, machine)


# What the speaker asked, the answer, and what of it is said aloud.
BRIEF_CASES = [
    ("Does the backup still run?", "Yes, every two hours.", "Yes, every two hours."),
    ("Is that commit still waiting?", "No. The release on Tuesday carried that commit.",
     "No. The release on Tuesday carried that commit."),
    ("Did anyone reply?", "No one replied to the letters yet, so I'm sending the second round tomorrow.",
     "No one replied to the letters yet, so I'm sending the second round tomorrow."),
    ("Is the overlay running?",
     "Yes, the overlay is running on both machines and the small bar now matches the caption design.",
     "Yes, the overlay is running on both machines."),
    ("Did the new server come up last night?",
     "No. The deploy stopped before the restart, so the old server kept running all night.", "No."),
    ("Sunday, are the sites live?", "Yes, they're live. I checked all eight on a phone and every form reached "
     "your inbox.", "Yes, they're live."),
    ("Are the letters out?", "Not yet, the letters are still going out and the last batch lands around nine "
     "tonight.", "Not yet, the letters are still going out."),
    ("Did the deploy work", "No, the deploy failed because the Pi ran out of disk space during the image build.",
     "No, the deploy failed."),
    ("It reached the previews?", "Yes, it reached every one of the thirteen previews that went out on the phone "
     "this morning.", "Yes."),
    ("Where are we on the letters?",
     "The site is live, and the letters go out at seven tomorrow morning with the new previews.",
     "The site is live, and the letters go out at seven tomorrow morning with the new previews."),
    # A yes or no asked for in so many words.
    ("Sunday. Did you not hear me say you told me differently yesterday? Yes or no?",
     "Yes, I heard it, and I set it aside as not said to me, which was wrong.", "Yes, I heard it."),
    # A "what" in the question asks for more than the word, so it is said whole.
    ("Sunday, what are you talking about? You tried my accounts?",
     "No. I didn't touch your accounts. I read today's send records directly, and that's where the "
     "twenty-three came from.",
     "No. I didn't touch your accounts. I read today's send records directly, and that's where the "
     "twenty-three came from."),
    ("Sunday, how did you give me an old answer? Explain.",
     "No lookup worked, so I gave you the desk's answer from last Thursday without checking it.",
     "No lookup worked, so I gave you the desk's answer from last Thursday without checking it."),
    ("Send the letter to Alex.", "Yes, it's on its way to him now and should land in a minute or two.",
     "Yes, it's on its way to him now and should land in a minute or two."),
    # An announcement answers no question, so it is never cut.
    ("", "No, the backup didn't run last night, because the disk was full when it started.",
     "No, the backup didn't run last night, because the disk was full when it started."),
]


# Text a person never says: a shell's error line, a stack trace, an error number or class, an
# exit code, a file path. Nothing that holds one is spoken, whichever path it came by.

MACHINE_CASES = [
    ("That one failed on me: zsh:cd:1: no such file or directory:", True),
    ("That one failed on me: zsh:cd:1: no such file or directory: /home/sunday/Development/sunday-voice", True),
    ("It stopped with a JSONDecodeError on the second line.", True),
    ("bash: line 1: sqlite3: command not found", True),
    ("Traceback (most recent call last): File RelayService.py", True),
    ("The script exited with exit code 1.", True),
    ("ssh: connect to host trenton-mac port 22: Connection refused", True),
    ("It's in ~/Development/sunday-voice now.", True),
    ("I couldn't start that one, because its folder isn't on your Mac.", False),
    ("The deploy failed because the Pi ran out of disk space.", False),
    ("Twenty-three previews have gone out today.", False),
    ("The error rate on the site is down to zero.", False),
    ("Mail hello at example.com today.", False),
    ("It's 1:15 now.", False),
]


# The written line, and what the voice is given. Each is checked by `SpokenFormUtility.py check` with this
# year fixed at 2026.
CASES = [
    ("The window is Oct 1 2026 00:00 CDT to Oct 15 10:52 CDT.",
     "The window is October first at midnight to October fifteenth at ten fifty-two."),
    ("We should only send between 7 and 5 p.m. CST.", "We should only send between 7 and five p.m."),
    ("It's 10:34 PM.", "It's ten thirty-four p.m."),
    ("It's 10:05 AM.", "It's ten oh five a.m."),
    ("The build finished at 10:13 with thirty nine previews.", "The build finished at ten thirteen with thirty nine previews."),
    ("It runs at 13:45.", "It runs at one forty-five p.m."),
    ("Meet at 12:00 PM.", "Meet at noon."),
    ("The call is at 9 AM on Friday.", "The call is at nine a.m. on Friday."),
    ("Your $147.57 payout lands Thursday.",
     "Your one hundred forty-seven dollars and fifty-seven cents payout lands Thursday."),
    ("You kept $243.79 net.", "You kept two hundred forty-three dollars and seventy-nine cents net."),
    ("That's $1,800 for the build.", "That's one thousand eight hundred dollars for the build."),
    ("Fees were $0.50.", "Fees were fifty cents."),
    ("Revenue hit $1.5M.", "Revenue hit one point five million dollars."),
    ("The numbers add up: 792.30 − 24.77 = 767.53.", "The numbers add up: 792.30 minus 24.77 equals 767.53."),
    ("It's due Oct 2.", "It's due October second."),
    ("It shipped on Thu, Oct 15.", "It shipped on Thursday, October fifteenth."),
    ("Renewal is on 2026-10-27.", "Renewal is on October twenty-seventh."),
    ("The cert expires 2027-01-03.", "The cert expires January third, twenty twenty-seven."),
    ("It renews on 11/3.", "It renews on November third."),
    ("It started 3/14/2025.", "It started March fourteenth, twenty twenty-five."),
    ("Copied 1,204 files.", "Copied one thousand two hundred four files."),
    ("It answered in 250 ms.", "It answered in 250 milliseconds."),
    ("The disk has 64 GB free.", "The disk has 64 gigabytes free."),
    ("Wait 5 min and try.", "Wait 5 minutes and try."),
    ("About 2-3 days.", "About 2 to 3 days."),
    ("Open 9–5 on weekdays.", "Open 9 to 5 on weekdays."),
    ("Either Mac/PC works.", "Either Mac or PC works."),
    ("Mail hello@example.com today.", "Mail hello at example.com today."),
    ("It's live at https://www.example.com/status now.", "It's live at example.com now."),
    ("The previews (all eight) went out.", "The previews, all eight, went out."),
    ("Fix the copy, e.g. the hero line.", "Fix the copy, for example, the hero line."),
    ("Re-checked. Why: The earlier total counted everything.", "Re-checked. The earlier total counted everything."),
    ("Ranked #1 in town.", "Ranked number 1 in town."),
    ("It's 3x faster.", "It's 3 times faster."),
    ("It's ~40% done.", "It's about 40% done."),
    ("Since Oct. it has grown.", "Since October it has grown."),
    ("In December 2025 it launched.", "In December twenty twenty-five it launched."),
    ("You may want to wait.", "You may want to wait."),
    ("The site is live now.", "The site is live now."),
    ("Done. Both resumes are in Documents.", "Done. Both resumes are in Documents."),
    ("(Nothing new remains)", "Nothing new remains."),
    ("1,249 businesses have had two emails.", "One thousand two hundred forty-nine businesses have had two emails."),
    ("$40 a month, billed on the 1st.", "Forty dollars a month, billed on the 1st."),
]


def check() -> int:
    bad = 0
    for written, want in CASES:
        got = form(written, 2026)
        if got != want:
            bad += 1
            print(f"FAIL  {written!r}\n      got  {got!r}\n      want {want!r}")
    for asked, written, want in BRIEF_CASES:
        got = brief(written, asked)[0]
        if got != want:
            bad += 1
            print(f"FAIL  brief {written!r} for {asked!r}\n      got  {got!r}\n      want {want!r}")
    for line, want in MACHINE_CASES:
        got = machine(line)
        if bool(got) != want:
            bad += 1
            print(f"FAIL  machine {line!r}: got {got!r}, want {'machine text' if want else 'none'}")
    total = len(CASES) + len(BRIEF_CASES) + len(MACHINE_CASES)
    print(f"{total - bad}/{total} cases pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(check())
