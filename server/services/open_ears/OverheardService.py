"""What an open ear heard over Sunday's speech, decided and acted on."""

import asyncio
import time

import numpy as np

from constants.commands.SpokenCommandConstants import MUTE_SAID
from constants.voices.VoiceConfig import ECHO_LAG, log, OVER_AUDIO_GATE, RATE, spawn, SPEAKER
from services.barge_ins import BargeInService as bargein
from services.devices.CubeRegistryService import (
    computer_playing, keep_over, over_claim, over_live, said_lately, said_to_sunday)
from services.events.TaskService import end_owned
from services.outputs.SpeechOutService import speech_log
from services.speakers.WhoseVoiceService import directed, speaker_action, speaker_log, speaker_score, words_decide
from services.utterances import NonspeechService as nonspeech
from services.voices.VoiceModelService import transcribe_timed, voiceprint


class Overheard:
    """What an open ear heard over its speech, read and scored."""

    def __init__(self, seg: dict, heard: str, mine: str, his, tails: list, rec: dict, spk, action: str, enforce, spk_done):
        self.seg, self.heard, self.mine, self.his, self.tails = seg, heard, mine, his, tails
        self.rec, self.spk, self.action, self.enforce = rec, spk, action, enforce
        self.spk_done = spk_done     # logs what came of the voice score


class OverheardJudge:
    """Decides what was said over this device's speech."""

    def __init__(self, cube):
        self.cube = cube

    async def over_decide(self, seg: dict, audio: np.ndarray, at: float):
        """Talk-over with no wake word: a clear stop stops everything, a correction cuts in to answer, its
        name counts as a wake; anything else is dropped and changes nothing."""
        ctx, qid = seg["ctx"], seg["qid"]
        spk_task = spawn(speaker_score(audio))
        try:
            try:
                heard, spans = await asyncio.get_running_loop().run_in_executor(None, transcribe_timed, audio)
            except Exception:
                log.exception("open ear: transcription failed")
                await self.cube.open_ear.over_release(seg)
                return
            t_text = time.monotonic()
            spk = await spk_task
            enforce = SPEAKER and voiceprint.enforcing
            action, spk_why = speaker_action(spk, barge=True)
            if not enforce and action != "pass":
                spk_why = f"shadow, would {'ignore' if action == 'reject' else 'judge the words'}: {spk_why}"

            def spk_done(done: str, text: str = "") -> dict:
                return speaker_log("open ear", self.cube.device, qid, spk, action, spk_why, done, text or heard,
                                   {"kind": "open ear", "waited_ms": int(max(0.0, time.monotonic() - t_text) * 1000),
                                    "computer_audio": computer_playing()})

            keep_over(audio, self.cube.device, heard)
            if seg["dropped"]:
                return
            mine, his, tails = self.cube.open_ear.over_mine(seg, spans, at)
            rec = {"kind": "overheard", "at": time.time(), "qid": qid, "device": self.cube.device, "text": heard,
                   "talking": ctx["talking"], "seconds": round(len(audio) / RATE, 2),
                   "to_text_ms": int((t_text - seg["ended_at"]) * 1000)}
            if seg["stopped"]:
                speech_log({**rec, "command": "stop", "stopped_on": seg["stopped"],
                            "speaker": spk_done("stopped: a stop over its speech acts whoever says it")})
                self.over_log(seg, mine or heard, {"decision": "stop", "by": "partial", "ms": 0,
                                                   "reason": f"stopped at once on {seg['stopped']!r}"})
                return
            said = Overheard(seg, heard, mine, his, tails, rec, spk, action, enforce, spk_done)
            if await self.over_drop(said) or await self.over_named(said):
                return
            verdict = await self.over_verdict(said)
            if seg["dropped"]:
                return
            await self.over_act(said, verdict)
        finally:
            over_live.pop(id(seg), None)
            if seg["ducked"] and not seg["dropped"]:
                await self.cube.open_ear.over_release(seg)

    async def over_drop(self, said: "Overheard") -> bool:
        """Drops what is not the owner's words for Sunday: its own voice, no words, not the owner's voice. True when dropped."""
        seg, ctx, heard, mine, tails = said.seg, said.seg["ctx"], said.heard, said.mine, said.tails
        rec, spk_done = said.rec, said.spk_done
        if not said.his:
            await self.cube.open_ear.over_release(seg)
            speech_log({**rec, "discarded": "its own voice" if heard.strip() else "nothing",
                        "speaker": spk_done("its own voice")})
            log.info("heard over its speech, only its own voice: %s", heard or "(nothing)")
            return True
        no_words = nonspeech.junk(mine)
        if no_words and not any(bargein.STOP.match(x) for x in tails) \
                and not MUTE_SAID.match(" ".join(mine.split())):
            # A cough or a clatter over its speech, written down as a filler or a made-up word.
            await self.cube.open_ear.over_release(seg)
            speech_log({**rec, "discarded": "no words: " + no_words, "speaker": spk_done("no words: " + no_words, mine)})
            log.info("heard over its speech, no words (%s): %r", no_words, mine)
            return True
        if not over_claim(seg, self.cube):
            await self.cube.open_ear.over_release(seg)
            speech_log({**rec, "discarded": "heard on another device too", "speaker": spk_done("another device has it")})
            return True
        if not any(bargein.STOP.match(x) for x in tails):
            # Its own voice, written down badly enough that a few words looked like the speaker's:
            # mostly its own words, so dropped whole.
            own = bargein.own_voice(mine, " ".join(x for x in (said_lately(
                seg["t0"] - ECHO_LAG), ctx["saying"]) if x))
            if own:
                await self.cube.open_ear.over_release(seg)
                self.cube.open_ear.over_stats["own"] += 1
                speech_log({**rec, "discarded": "its own voice", "reason": own["why"],
                            "speaker": spk_done("its own voice")})
                log.info("heard over its speech, only its own voice (%s): %s", own["why"], mine)
                return True
        plain_stop = any(bargein.STOP.match(x) for x in tails + bargein.sentences(mine)) \
            or bool(MUTE_SAID.match(" ".join(mine.split())))
        if said.enforce and said.action == "reject" and not plain_stop and not words_decide(said.spk, self.cube):
            # Not the owner's voice: a TV, a phone, the other computer. It changes nothing.
            await self.cube.open_ear.over_release(seg)
            speech_log({**rec, "discarded": "not his voice", "speaker": spk_done("ignored", mine)})
            return True
        return False

    async def over_named(self, said: "Overheard") -> bool:
        """Words said to Sunday by name start a barge-in. True when they did."""
        seg, ctx, qid, mine = said.seg, said.seg["ctx"], said.seg["qid"], said.mine
        # Its name is enough over a computer's sound; a wake, here or on another device,
        # takes it itself.
        named = said_to_sunday(mine) if seg["gated"] in ("", OVER_AUDIO_GATE) else ""
        if named:
            # The speaker said its name: the barge-in a wake word starts, which may answer it.
            log.info("heard over its speech, said to Sunday: %s", named)
            await self.cube.open_ear.over_duck(seg)
            seg["ducked"] = []           # the barge-in owns the volume now
            self.cube.t_end = seg["ended_at"]
            ctx["spk"] = said.spk
            self.over_turn(qid, ctx, named, seg["t0"])
            return True
        return False

    async def over_verdict(self, said: "Overheard") -> dict:
        """What the speaker's words over its speech ask for."""
        seg, ctx, mine, tails = said.seg, said.seg["ctx"], said.mine, said.tails
        if any(bargein.STOP.match(x) for x in tails):
            # A stop run into the sentence of its own voice around it.
            verdict = {"decision": "stop", "by": "regex", "ms": 0, "reason": "explicit stop", "text": mine, "echo": 0}
        elif seg["gated"]:
            stop = any(bargein.STOP.match(x) for x in bargein.sentences(mine))
            verdict = {"decision": "stop" if stop else "continue", "by": "regex" if stop else "code", "ms": 0,
                       "reason": "explicit stop" if stop else f"{seg['gated']}, and not plainly a stop",
                       "text": mine, "echo": 0}
        else:
            if bargein.may_want_sunday(mine):
                await self.cube.open_ear.over_duck(seg)    # quieter while the judge reads it
            verdict = await bargein.decide(mine, ctx["saying"], ctx["question"], addressed=False)
        return verdict

    async def over_act(self, said: "Overheard", verdict: dict):
        """Act on the verdict: stop everything, answer a correction, or let it go on."""
        seg, ctx, qid, mine = said.seg, said.seg["ctx"], said.seg["qid"], said.mine
        rec, spk_done = said.rec, said.spk_done
        decision = verdict["decision"] if verdict["by"] != "echo" else "echo"
        if decision == "redirect" and said.enforce and said.action in ("borderline", "reject") \
                and await directed(mine) is False:
            verdict = {**verdict, "decision": "continue", "by": "speaker",
                       "reason": "not plainly his voice, and not said to Sunday"}
            decision = "continue"
        if decision != "redirect":
            self.over_log(seg, mine, verdict)     # a redirect is logged where it is acted on
        if decision == "stop":
            speech_log({**rec, "command": "stop",
                        "speaker": spk_done("stopped: a stop over its speech acts whoever says it", mine)})
            await self.cube.barges.stop_everything("stop (heard over its speech)")
            seg["ducked"] = []
            return
        if decision == "redirect":
            # An explicit correction: cut what is being said and answer it, as a barge-in would.
            spk_done("redirect", mine)
            ctx["verdict"] = verdict
            ctx["spk"] = said.spk
            await self.cube.open_ear.over_duck(seg)
            seg["ducked"] = []
            self.cube.t_end = seg["ended_at"]
            self.over_turn(qid, ctx, verdict.get("text") or mine, seg["t0"])
            return
        await self.cube.open_ear.over_release(seg)
        why = "its own voice" if decision == "echo" else "heard while talking, not addressed"
        speech_log({**rec, "discarded": why, "reason": verdict.get("reason", ""),
                    "speaker": spk_done("dropped: " + why, mine)})
        log.info("%s (%s, by %s): %s", why, verdict.get("reason", ""), verdict.get("by", ""), mine)

    def over_log(self, seg: dict, heard: str, verdict: dict):
        ctx = seg["ctx"]
        speech_log({"kind": "barge", "at": time.time(), "qid": seg["qid"], "device": self.cube.device, "text": heard,
                    "decision": verdict["decision"], "reason": verdict.get("reason", ""), "by": verdict.get("by", ""),
                    "ms": verdict.get("ms", 0), "echo_words": verdict.get("echo", 0), "talking": ctx["talking"],
                    "question": ctx["question"], "saying": ctx["saying"][-300:], "wake": False,
                    "after_s": round(time.time() - ctx["at"], 2)})
        log.info("heard over its speech: %s (%s, by %s in %d ms): %s", verdict["decision"].upper(),
                 verdict.get("reason", ""), verdict.get("by", ""), verdict.get("ms", 0), heard)

    def over_turn(self, qid: str, ctx: dict, heard: str, began: float = 0.0):
        """Hand what the speaker said over it to the barge-in path, as if it had been said after a wake."""
        task = spawn(self.cube.taker.turn(None, qid, False, computer_playing(), ctx, heard=heard,
                               began=began or None, spk=ctx.get("spk")))
        task.qid = qid
        self.cube.turns.add(task)
        task.add_done_callback(self.cube.turns.discard)
        task.add_done_callback(lambda _t: end_owned(qid))
