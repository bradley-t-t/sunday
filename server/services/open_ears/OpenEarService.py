"""The open ear on one device: its mic while it talks, with no wake word."""

import asyncio
import time
from collections import deque

import numpy as np

from constants.voices.VoiceConfig import (
    AUDIO_GATE, log, OVER, OVER_AUDIO_GATE, OVER_CUE_HOLD, OVER_DUCK_DB, OVER_END_SILENCE, OVER_KEEP, OVER_LOUD_HOLD,
    OVER_MAX, OVER_PAD, OVER_PARTIAL_EVERY, OVER_TAIL, OVER_VAD_GAIN, OVER_WINDOW, RATE, spawn)
from services.barge_ins import BargeInService as bargein
from services.devices import MuteService as mute
from services.devices.CubeRegistryService import (
    computer_playing, cubes, keep_over, over_claim, over_live, said_around, said_to_sunday)
from services.dictations.HouseDictationService import dictating
from services.modes import TalkModeService as talk
from services.outputs.SpeechOutService import new_qid
from services.voices.VoiceModelService import new_vad, transcribe_timed
from services.voices.VoiceStreamService import kokoro


class OpenEar:
    """Follows the speaker's words over this device's own voice."""

    def __init__(self, cube):
        self.cube = cube
        self.over_audio = deque()      # (first sample, samples) of the open ear, the last OVER_KEEP seconds
        self.over_n = 0                # samples heard by the open ear since it opened
        self.over_base = 0             # the sample the open ear's detector counts from
        self.over_stats = {"from": 0, "speech": 0, "own": 0, "read": 0, "partials": 0}
        self.over_idle = False         # the open ear's last audio was heard while quiet
        self.over_levels = deque(maxlen=500)   # dBFS of each 20 ms the open ear heard, the last 10 s

    def over_open(self, on: bool):
        """The device started or stopped streaming its mic while it talks."""
        if on:
            if self.cube.over_vad is None and OVER:
                self.cube.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
                self.over_base = self.over_n
                self.over_stats = {"from": self.over_n, "speech": 0, "own": 0, "read": 0, "partials": 0}
            return
        if self.cube.over_vad is None:
            return
        self.cube.over_vad = None
        if self.cube.over_seg is not None:
            # It stopped talking while the speaker was still speaking: decide on what was heard.
            self.over_end(self.cube.over_seg, self.over_n)
        st = self.over_stats
        if self.over_n > st["from"]:
            keep_over(self.over_clip(st["from"], self.over_n), self.cube.device, "", "last-ear")
        log.info("open ear on %s: %.1f s heard, %d stretch(es) of speech, %d only its own voice, %d read again "
                 "(%d running transcripts)", self.cube.device, (self.over_n - st["from"]) / RATE, st["speech"], st["own"],
                 st["read"], st["partials"])

    def over_clip(self, a: int, b: int) -> np.ndarray:
        parts = [x[max(a - start, 0):b - start] for start, x in self.over_audio if start + len(x) > a and start < b]
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)

    def on_over_audio(self, pcm: bytes) -> bytes | None:
        """The open ear's audio: talk-over while speaking (BargeInService.py); when quiet and always listening,
        speech opens a listen, and the audio from just before is returned to hear first."""
        samples = talk.pcm_float(pcm)
        # What is dictated is never kept, here either.
        self.over_audio.append((self.over_n, np.zeros_like(samples) if dictating() else samples))
        self.over_n += len(samples)
        while self.over_audio and self.over_n - self.over_audio[0][0] > OVER_KEEP * RATE:
            self.over_audio.popleft()
        self.over_levels.append(10 * np.log10(float(np.square(samples).mean()) + 1e-12))
        if self.cube.quiet_ear.idle_ok():
            return self.cube.quiet_ear.idle_audio(samples)
        if self.over_idle:
            # Quiet until now: the open ear's own detector starts afresh from this audio.
            self.over_idle, self.cube.quiet_ear.idle_vad, self.cube.quiet_ear.idle_heard, self.cube.quiet_ear.idle_skip = False, None, None, False
            self.cube.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
            self.over_base = self.over_n - len(samples)
        vad = self.cube.over_vad
        vad.accept_waveform(np.clip(samples * OVER_VAD_GAIN, -1.0, 1.0))
        seg = self.cube.over_seg
        if seg is None and vad.is_speech_detected():
            seg = self.over_begin(self.over_base + vad.current_segment.start)
        ended = None
        while not vad.empty():
            ended = self.over_base + vad.front.start + len(vad.front.samples)
            vad.pop()
        if seg is None:
            return
        if ended is None and self.over_loud(seg):
            seg["loud_at"] = time.monotonic()
            spawn(self.over_duck(seg))
        elif seg["ducked"] and not seg["stopped"] and (seg["loud_at"] or seg["cue_at"]) and time.monotonic() - \
                max(seg["loud_at"], seg["cue_at"]) > (OVER_CUE_HOLD if seg["cue_at"] else OVER_LOUD_HOLD):
            # Turned down for a loud stretch that holds nothing for Sunday, or for its name a
            # while ago: back up now, without waiting for its own voice to let the stretch end.
            spawn(self.over_release(seg))
        if ended is not None:
            self.over_end(seg, ended)
        elif self.over_n - seg["from"] > OVER_MAX * RATE:
            # Sound that never pauses holds the detector open: decide on what is there and start afresh.
            self.cube.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
            self.over_base = self.over_n
            self.over_end(seg, self.over_n)
        elif not seg["ignore"] and not seg["dropped"] and not seg["busy"] and not seg["stopped"] \
                and not kokoro["busy"] and time.monotonic() - seg["last_partial"] > OVER_PARTIAL_EVERY:
            seg["busy"] = True
            seg["last_partial"] = time.monotonic()
            tail = max(seg["from"], self.over_n - int(OVER_TAIL * RATE))
            if tail > seg["covered"]:
                seg["gap"] = True            # some of it was never read as it went
            seg["covered"] = self.over_n
            self.over_stats["partials"] += 1
            spawn(self.over_partial(
                seg, self.over_clip(tail, self.over_n), time.monotonic() - (self.over_n - tail) / RATE, tail))

    def over_loud(self, seg: dict) -> bool:
        """The last 0.3 s is plainly louder than its own residual voice over the 10 s before."""
        if seg["ignore"] or seg["dropped"] or seg["gated"] or seg["ducked"] or seg["loud_at"] or seg["stopped"]:
            return False
        lv = list(self.over_levels)
        if len(lv) < 125:
            return False
        recent = 10 * np.log10(np.mean(np.power(10, np.array(lv[-15:]) / 10)))
        return recent > np.percentile(lv[:-25], 90) + OVER_DUCK_DB

    def over_begin(self, start: int) -> dict:
        """Speech over its own voice. Nothing is cut or answered on the strength of it; the
        talking devices are turned down only once the words show it is the speaker."""
        now = time.monotonic()
        frm = max(start - int(OVER_PAD * RATE), self.over_audio[0][0] if self.over_audio else 0)
        talking = [d for d in dict.fromkeys([self.cube] + list(cubes)) if d.is_talking()]
        ignore = "muted" if mute.muted else "dictating" if dictating() else "nothing is talking" if not talking else ""
        # Only a plain stop counts while a computer plays sound or another device's mic is open:
        # anything else could be answered twice.
        stop_only = (OVER_AUDIO_GATE if AUDIO_GATE and computer_playing() else
                     "another device is listening" if any(c.vad is not None for c in cubes) else "")
        seg = {"from": frm, "t0": now - (self.over_n - frm) / RATE, "t1": now, "qid": new_qid(), "ignore": ignore,
               "ctx": {**self.cube.barges.barge_context(talking), "over": True} if not ignore else None,
               "gated": stop_only, "ducked": [], "stopped": "", "busy": False,
               "last_partial": now - OVER_PARTIAL_EVERY / 2, "ended_at": None, "dropped": "",
               "covered": frm, "gap": False, "his_seen": False, "loud_at": 0.0, "cue_at": 0.0,
               "quiet": 0, "quiet_from": 0, "his_from": None}
        self.cube.over_seg = seg
        over_live[id(seg)] = seg
        if not ignore:
            self.over_stats["speech"] += 1
        return seg

    def over_mine(self, seg: dict, spans: list, at: float) -> tuple:
        """(sentences holding the speaker's words, those words, the speaker's run ending each). A sentence
        is dropped if what's left after removing Sunday's words loosely matches what it was playing."""
        ctx = seg["ctx"]
        kept, his, tails = [], [], []
        for sentence, a, b in spans:
            stripped, _ = bargein.strip_echo(sentence, ctx["saying"])
            around = said_around(ctx["devices"], at + a - OVER_WINDOW[0], at + b + OVER_WINDOW[1])
            words = bargein.his_words(stripped, around)
            if words:
                kept.append(" ".join(stripped.split()))
                his += words
                tails.append(bargein.his_tail(stripped, around))
        return " ".join(kept), his, [t for t in tails if t]

    async def over_duck(self, seg: dict):
        if seg["ducked"] or seg["dropped"]:
            return
        seg["ducked"] = [d for d in seg["ctx"]["devices"] if d.is_talking()]
        for d in seg["ducked"]:
            await d.send(type="duck", on=True, why="heard him over its speech")

    async def over_release(self, seg: dict):
        """Full volume again, wherever this segment turned it down and nothing else holds it down."""
        ducked, seg["ducked"] = seg["ducked"], []
        for d in ducked:
            if any(c.barge and not c.barge.get("unducked") and d in c.barge["devices"] for c in cubes) or \
                    any(c.over_seg is not None and c.over_seg is not seg and d in c.over_seg["ducked"] for c in cubes):
                continue
            await d.send(type="duck", on=False)

    async def over_partial(self, seg: dict, audio: np.ndarray, at: float, tail: int):
        """A running transcript during talk-over: stop on a plain stop, duck on its name, and decide when
        the speaker finishes rather than when its own voice lets the detector end."""
        try:
            text, spans = await asyncio.get_running_loop().run_in_executor(None, transcribe_timed, audio)
            if seg["dropped"] or seg["stopped"] or seg["ended_at"]:
                return
            mine, his, tails = self.over_mine(seg, spans, at)
            if not his:
                if seg["his_seen"] and self.cube.over_seg is seg:
                    seg["quiet"] += 1
                    if seg["quiet"] == 1:
                        seg["quiet_from"] = tail
                    elif self.cube.over_vad is not None:
                        # Two running transcripts in a row with nothing of the speaker's: finished.
                        self.cube.over_vad = new_vad(OVER_END_SILENCE, OVER_MAX)
                        self.over_base = self.over_n
                        self.over_end(seg, min(seg["quiet_from"] + int(0.6 * RATE), self.over_n))
                return
            seg["his_seen"] = True
            seg["quiet"] = 0
            if seg["his_from"] is None:
                seg["his_from"] = tail
            plain = any(bargein.PLAIN_STOP.match(x) for x in bargein.sentences(mine) + tails)
            if plain or (seg["gated"] in ("", OVER_AUDIO_GATE) and said_to_sunday(mine)):
                seg["cue_at"] = time.monotonic()
                await self.over_duck(seg)    # it could be for Sunday: turned down while it is decided
            if plain and over_claim(seg, self.cube):
                seg["stopped"] = mine
                log.info("heard over its speech: stopped at once on %r, %.2f s into it", mine,
                         time.monotonic() - seg["t0"])
                await self.cube.barges.stop_everything("stop (heard over its speech)")
                seg["ducked"] = []
        finally:
            seg["busy"] = False

    def over_end(self, seg: dict, end: int):
        if self.cube.over_seg is seg:
            self.cube.over_seg = None
        if seg["ignore"] or seg["dropped"] or end - seg["from"] < int(0.3 * RATE):
            over_live.pop(id(seg), None)
            if seg["ducked"]:
                spawn(self.over_release(seg))
            return
        now = time.monotonic()
        seg["t1"] = now - (self.over_n - end) / RATE
        seg["ended_at"] = now
        if not (seg["his_seen"] or seg["gap"] or seg["busy"]) and seg["covered"] >= end:
            # Read all the way through as it went, and every word of it was its own: no
            # need to read it again. Most of what the open ear hears is this.
            self.over_stats["own"] += 1
            over_live.pop(id(seg), None)
            if seg["ducked"]:
                spawn(self.over_release(seg))
            return
        # Start a little before the speaker's first words: read with seconds of its own voice, the
        # recognizer folds them into its sentence.
        frm = seg["from"] if seg["his_from"] is None or seg["gap"] else \
            max(seg["from"], seg["his_from"] - int(1.2 * RATE))
        audio = self.over_clip(frm, min(end + int(0.2 * RATE), self.over_n))
        self.over_stats["read"] += 1
        spawn(self.cube.overheard.over_decide(seg, audio, seg["t0"] + (frm - seg["from"]) / RATE))
