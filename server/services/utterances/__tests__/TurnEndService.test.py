#!/usr/bin/env python3
"""TurnEndService.py's test: the rules, decide(), and the model if it is there. Run it by path:

    python3 services/utterances/__tests__/TurnEndService.test.py [models_dir]

With no models_dir it uses the models/ folder at the top of server/.
"""
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/
from services.utterances import NonspeechService as nonspeech  # noqa: E402
from services.utterances.TurnEndService import (  # noqa: E402
    CEILING_S, EARLIEST_S, RATE, TurnEnd, explain, features, model_path)


# (transcript, reads finished). Parakeet's own punctuation and capitals; the first block is real
# requests as they were transcribed once the speaker had stopped.
TEXT_CASES = [
    ("Sunday. What time is it?", True),
    ("Sunday, what's the square root of five hundred?", True),
    ("Sunday Sunday, what time is it?", True),
    ("What's up?", True),
    ("Really?", True),
    ("Shut up.", True),
    ("Wait.", True),
    ("Huh? No, I didn't.", True),
    ("Uh-huh. Nice booty.", True),
    ("Sunday. Stop talking.", True),
    ("I'm standing. Any news on the phone? Nothing.", True),
    ("Wait, wait, Er, how? How do I start?", True),
    ("How will you eat dominoes and not the good pizza? What do you want from dominoes?", True),
    ("Sunday, I don't think you answered me.", True),
    ("Turn off the lights.", True),
    ("Turn the lights on.", True),
    ("Turn it off.", True),
    ("Turn the volume up.", True),
    ("Set a timer for ten minutes.", True),
    ("Set a timer for 10 minutes.", True),
    ("Set an alarm for 7 a.m.", True),
    ("What's the weather like?", True),
    ("What's the weather tomorrow?", True),
    ("Call Mr. Smith.", True),
    ("It's 3.5 degrees out.", True),
    ("Stop.", True),
    ("Thanks.", True),
    ("Thank you, Sunday.", True),
    ("Turn off the lights, please.", True),
    ("Turn off the lights. Thanks.", True),
    ("Yes.", True),
    ("No.", True),
    ("Okay.", True),
    ("Okay then.", True),
    ("So yeah.", True),
    ("Never mind.", True),
    ("What's that?", True),
    ("Look at that.", True),
    ("Stop that.", True),
    ("I think so.", True),
    ("Is that so?", True),
    ("Give it an hour or so.", True),
    ("What's it for?", True),
    ("What are you looking at?", True),
    ("Who is it from?", True),
    ("Come in.", True),
    ("Hold on.", True),
    ("Can I?", True),
    ("Tell her.", True),
    ("What do you mean?", True),
    ("Play some music.", True),
    ("Remind me to call Mom at five.", True),
    ("What's on the calendar today?", True),
    ("Lock the front door!", True),
    # Not finished.
    ("", False),
    ("Sunday.", False),
    ("Sunday?", False),
    ("Hey, Sunday.", False),
    ("Okay Sunday, um.", False),
    ("Sunday. Sunday.", False),
    ("Set a timer for.", False),
    ("Remind me to.", False),
    ("Turn off the.", False),
    ("Turn on.", False),
    ("What's the weather in.", False),
    ("What's the weather in?", False),
    ("What's the capital of?", False),
    ("How about?", False),
    ("Turn off the lights and.", False),
    ("Can you play my.", False),
    ("I need to call, um.", False),
    ("What time is it? And.", False),
    ("Turn off the lights. Actually.", False),
    ("What time is it? Also.", False),
    ("Set a timer. For ten.", False),
    ("Does that make any sense to you? He says he.", False),
    ("Turn off the lights. Kitchen.", False),
    ("Did he?", True),
    ("Within a month, let's say. Two weeks.", True),
    ("I am the one. Alright, then.", True),
    ("So.", False),
    ("Well.", False),
    ("Uh.", False),
    ("I was wondering if.", False),
    ("The thing is.", False),
    ("I think that.", False),
    ("Play the one which.", False),
    ("Turn off the lights because.", False),
    ("I'm.", False),
    ("Let's.", False),
    ("And then.", False),
    ("Tell me about.", False),
    ("Add milk, eggs and.", False),
    ("Turn off the lights", False),
    ("Set a timer for ten minutes,", False),
    ("Remind me to call...", False),
    ("Sunday. I don't think", False),
    ("A month ago, Gus was trying", False),
]

# Whisper's features for a fixed test sound, from transformers 5.22.2's WhisperFeatureExtractor
# (chunk_length=8, do_normalize=True): (mean, std) and (mel bin, frame, value).
GOLDEN_STATS = (-0.104757, 0.306153)
GOLDEN_POINTS = [(8, 520, 0.39812), (14, 560, 0.01949), (25, 600, 1.44322), (33, 640, -0.13218),
                 (41, 680, -0.17837), (25, 745, 1.4433), (3, 799, -0.15876)]


def _test_sound() -> np.ndarray:
    """A 300 Hz to 3 kHz sweep with a 1 kHz tone over it, 2.5 s, then 0.5 s of a faint hum."""
    t = np.arange(int(2.5 * RATE)) / RATE
    x = 0.3 * np.sin(2 * np.pi * (300 * t + (2700 / 5.0) * t ** 2)) + 0.1 * np.sin(2 * np.pi * 1000 * t)
    return np.concatenate([x, 0.001 * np.sin(2 * np.pi * 50 * np.arange(RATE // 2) / RATE)]).astype(np.float32)


TESTS = Path(__file__).resolve().parent
SERVER = TESTS.parents[2]       # the top of server/


def _clip(path: Path):
    return nonspeech._read_wav(path) if path.exists() else None


def _check_words(check):
    """The words alone, finished or not."""
    for text, want in TEXT_CASES:
        got, why = explain(text)
        check(got == want, f"words {text!r}: {got} ({why}), want {want}")
    print(f"words: {len(TEXT_CASES)} cases, {sum(w for _, w in TEXT_CASES)} finished and "
          f"{sum(not w for _, w in TEXT_CASES)} not")


def _check_features(check):
    """The features, against Whisper's."""
    f = features(_test_sound())
    check(f.shape == (1, 80, 800) and f.dtype == np.float32, f"features shape {f.shape} {f.dtype}")
    check(abs(float(f.mean()) - GOLDEN_STATS[0]) < 1e-4 and abs(float(f.std()) - GOLDEN_STATS[1]) < 1e-4,
          f"features mean/std {f.mean():.6f}/{f.std():.6f}, want {GOLDEN_STATS}")
    worst = max(abs(float(f[0, i, j]) - v) for i, j, v in GOLDEN_POINTS)
    check(worst < 1e-3, f"features differ from Whisper's by {worst:.2e}")
    long = features(np.tile(_test_sound(), 4))            # 12 s: only the last 8 s count
    check(long.shape == (1, 80, 800), "features of 12 s")
    print("features: Whisper's log-mel to within", f"{worst:.1e}")


def _check_rules(check, quiet, done_text):
    """The rules alone: no model asked for."""
    words = TurnEnd()
    open_text = "Set a timer for."
    for s, text, want in [(0.3, done_text, False), (0.3, open_text, False), (0.5, done_text, True),
                          (0.5, open_text, False), (1.0, done_text, True), (1.0, open_text, False),
                          (1.8, done_text, True), (1.8, open_text, True), (1.8, "", True), (2.5, open_text, True)]:
        v = words.decide(quiet, text, s)
        check(v["done"] == want and v["p"] is None and isinstance(v["ms"], int) and v["why"],
              f"words alone at {s} s, {text!r}: {v}, want done={want}")
    v = words.decide(quiet, done_text, 0.5)
    check("words alone" in v["why"], f"words alone should say so: {v['why']!r}")
    missing = TurnEnd(path="/nonexistent/smart-turn.onnx")
    v = missing.decide(quiet, done_text, 0.6)
    check(not missing.has_model and v["done"] and "no model file" in v["why"], f"a missing model file: {v}")
    print("decide(), words alone: 0.3 / 0.5 / 1.0 / 1.8 s as expected")


def _check_silences(check, te, whole, cut_src, room):
    """Whole and cut sentences, at each length of silence."""
    for s in (0.3, 0.5, 1.0, 1.8):
        done = whole[: int((6.12 + s) * RATE)]
        cut = np.concatenate([cut_src[: int(2.62 * RATE)], np.resize(room, int(s * RATE))])
        a = te.decide(done, "Sunday. What time is it?", s)
        # The words are made to read finished so that only the voice can hold it open.
        b = te.decide(cut, "Sunday. You're activating.", s)
        if s < EARLIEST_S:
            check(not a["done"] and not b["done"] and a["p"] is None, f"model at {s} s: {a} {b}")
        elif s >= CEILING_S:
            check(a["done"] and b["done"] and b["p"] is None, f"model at {s} s: {a} {b}")
        else:
            check(a["done"] and a["p"] >= te.threshold, f"whole sentence at {s} s: {a}")
            check(not b["done"] and b["p"] < te.threshold, f"cut sentence at {s} s: {b}")
            c = te.decide(cut, "Sunday. You're activating", s)
            check(not c["done"] and c["p"] is None, f"unfinished words skip the model: {c}")


def _check_early(check, te, whole, cut_src, room):
    """An early call remembered, and a snapshot decided late."""
    # Asked early (0.25 s in, beside the transcription), the answer is remembered for 0.5 s.
    end = int(6.12 * RATE)
    te._cache.clear()
    t0 = time.perf_counter()
    p_early = te.probability(whole[: end + RATE // 4], 0.25)
    fresh_ms = (time.perf_counter() - t0) * 1000
    v = te.decide(whole[: end + RATE // 2], "Sunday. What time is it?", 0.5)
    check(v["done"] and v["p"] == round(p_early, 3) and v["ms"] < 20,
          f"an early probability() is reused by decide(): {p_early:.3f} then {v}")
    # A snapshot taken at the start of the pause, decided after a longer silence:
    # the model sees the same clip, and the clock's silence never trims the speaker's last word.
    snap = whole[: end + RATE // 2]
    late = te.decide(snap, "Sunday. What time is it?", 0.9, quiet_s=0.5)
    check(late["done"] and late["p"] == v["p"], f"decide() with quiet_s: {late}, want p {v['p']}")
    p_cut = te.probability(np.concatenate([cut_src[: int(2.62 * RATE)], np.resize(room, RATE // 2)]), 0.5)
    print(f"model: loaded in {te.load_ms} ms; whole p {p_early:.2f}, cut p {p_cut:.2f}; "
          f"one call {fresh_ms:.0f} ms, decide() after an early call {v['ms']} ms")


def _check_loaded(check, path):
    """The model itself, on the owner's recorded voice."""
    te = TurnEnd(path=path)
    check(te.has_model, f"the model did not load: {te.model_why}")
    # The owner's voice from the Mac's microphone (the fixtures): "Sunday. What time is it?" whole,
    # its speech ending 6.12 s in, and "Sunday. You're activating" cut off 2.62 s in, before
    # the rest of the sentence, with the room's own sound after it.
    whole = _clip(SERVER / "__tests__" / "fixtures" / "mac_wakes" / "yeah-sunday-what-time.wav")
    cut_src = _clip(TESTS / "fixtures" / "cut-off-wake.wav")
    if te.has_model and whole is not None and cut_src is not None:
        room = cut_src[int(0.05 * RATE):int(0.45 * RATE)]
        _check_silences(check, te, whole, cut_src, room)
        _check_early(check, te, whole, cut_src, room)
    elif te.has_model:
        print("model: loaded, but the fixture clips are missing; inference not checked")


def _check_model(check, models_dir, quiet, done_text):
    """The model, where its file is."""
    path = model_path(models_dir if models_dir else SERVER / "models")
    if not path.exists():
        print(f"model: skipped, no file at {path}")
    else:
        try:
            import onnxruntime  # noqa: F401
            have_ort = True
        except Exception:
            have_ort = False
        if not have_ort:
            te = TurnEnd(path=path)
            v = te.decide(quiet, done_text, 0.6)
            check(v["done"] and "onnxruntime" in v["why"], f"without onnxruntime: {v}")
            print("model: skipped, onnxruntime is not installed; the words decide alone, as they should")
        else:
            _check_loaded(check, path)


def selftest(models_dir=None) -> int:
    failed = []

    def check(ok, what):
        if not ok:
            failed.append(what)
            print("FAIL", what)

    _check_words(check)
    _check_features(check)
    done_text = "Set a timer for ten minutes."
    quiet = np.zeros(RATE * 2, dtype=np.float32)
    _check_rules(check, quiet, done_text)
    _check_model(check, models_dir, quiet, done_text)
    print("selftest:", "FAILED " + str(len(failed)) if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(selftest(sys.argv[1] if len(sys.argv) > 1 else None))
