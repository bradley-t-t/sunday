"""One turn from the end of the listen to its answer."""

import asyncio
import time

import numpy as np

from constants.commands.SpokenCommandConstants import MUTE_SAID
from constants.voices.VoiceConfig import ECHO_LAG, log, OWN_TAIL, RATE, spawn
from services.barge_ins import BargeInService as bargein
from services.claude_sessions.VoiceSessionService import inflight
from services.devices.CubeRegistryService import computer_playing, said_lately
from services.events.TaskService import end_owned, task
from services.modes import TalkModeService as talk
from services.modes.TalkSwitchService import convo
from services.outputs.SpeechOutService import broadcast, talk_mode
from services.phones.TwinQuestionService import twin_claim
from services.speakers.WhoseVoiceService import directed, followed_up, words_decide
from services.turns.HeardTurnService import HeardTurn
from services.turns.SpokenAnswerService import SpokenAnswer
from services.utterances import NonspeechService as nonspeech
from services.memories.VoiceNotesService import notes
from utils.barge_ins.BargeInPhraseUtility import go_on
from services.waits.WaitGivenService import wait_feedback


class TurnTaker:
    """Takes a finished listen and answers it."""

    def __init__(self, cube):
        self.cube = cube

    def start_turn(self, segment, heard: str | None = None, scored=None, spk_future=None):
        barge, self.cube.barge = self.cube.barge, None
        if self.cube.unmute_only:
            task = spawn(self.cube.commands.unmute_check(segment))
            if barge:
                spawn(self.cube.barges.release_barge(barge, go_on("muted"), "", self.cube.qid))
        elif self.cube.followup and time.monotonic() < self.cube.enroll_until:
            self.cube.enroll_until = 0.0
            task = asyncio.create_task(self.cube.enrollment.enroll_capture(segment, self.cube.qid))
        else:
            began = self.cube.t_end - len(segment) / RATE if segment is not None else None
            # Woken while it was talking, its own voice can be in what it heard; woken quiet,
            # only the last moment of it; a follow-up window opens once its playback is over.
            own_after = None if barge else self.cube.listen_started - (0.0 if self.cube.followup else OWN_TAIL)
            wake = {"preroll": self.cube.preroll, "info": self.cube.wake_info, "hold": self.cube.hold, "cleared": self.cube.checks.spk_ok,
                    "prob": (self.cube.wake_info or {}).get("prob"), "words": self.cube.words_ok, "by_word": self.cube.by_word,
                    "judged": getattr(self.cube.checks, "judged", False),
                    "named": getattr(self.cube, "named", False), "idle": self.cube.idle}
            task = spawn(self.turn(segment, self.cube.qid, self.cube.followup, computer_playing(), barge,
                                   heard=heard, began=began, own_after=own_after, wake=wake,
                                   pre_scored=scored, spk_future=spk_future))
        task.qid = self.cube.qid
        self.cube.turns.add(task)
        task.add_done_callback(self.cube.turns.discard)
        # However the turn ends (answered, cut off, failed, its cube gone), nothing it
        # started stays in the queue.
        qid = self.cube.qid
        task.add_done_callback(lambda _t: end_owned(qid))

    async def turn_barge(self, said: "HeardTurn", barge: dict, recent: str) -> str | None:
        """Someone talked over Sunday. None when that ends the turn; otherwise the note that goes in front of
        a correction, or ""."""
        qid, followup, heard, spk_done = said.qid, said.followup, said.heard, said.spk_done
        enforce, always, spk, action, spk_why = said.enforce, said.always, said.spk, said.action, said.spk_why
        redirect_note = ""
        if enforce and action == "reject" and not always and not words_decide(spk, self.cube):
            # Not the owner's voice over Sunday's: it keeps talking at full volume, and nothing is answered.
            await self.cube.barges.release_barge(barge, {"decision": "continue", "reason": "not his voice: " + spk_why,
                                             "by": "speaker", "ms": spk.get("ms", 0)}, heard, qid)
            await self.cube.hearing.ignore(qid, heard, followup, "not his voice", spk_done("ignored"))
            return None
        # Only a stop or a correction cuts it off. A device that woke on its own speech acts only on
        # a plain one (strict), unless the voice is plainly the owner's.
        strict = self.cube in barge["devices"] and not (enforce and spk.get("verdict") == "accept")
        if MUTE_SAID.match(heard.strip()):
            verdict = {"decision": "stop", "reason": "mute", "by": "regex", "ms": 0}
        elif barge["early"]:
            rest, _ = bargein.strip_echo(heard, barge["saying"])
            stop = bool(bargein.STOP.match(" ".join(rest.split()))) or not rest.strip()
            verdict = {"decision": "stop" if stop else "redirect", "by": "partial", "ms": 0,
                       "reason": f"stopped at once on {barge['early']!r}" + ("" if stop else ", then answering the rest")}
        elif barge.get("verdict"):
            verdict = barge["verdict"]     # the open ear already decided: a correction
        else:
            verdict = await bargein.decide(heard, barge["saying"], barge["question"], recent=recent,
                                           strict=strict)
        decision = await self.cube.barges.release_barge(barge, verdict, heard, qid)
        if verdict.get("by") == "echo":
            # Nothing was said: the mic heard Sunday's own voice. Never answered.
            log.info("discarded (its own voice): %s", heard)
            self.cube.log_heard(qid, heard, followup=followup, discarded="its own voice coming back through the mic",
                           speaker=spk_done("its own voice"))
            await self.cube.dropped(qid)
            return None
        if verdict.get("echo"):
            log.info("took its own words out of what was heard: %s -> %s", heard, verdict["text"])
            heard = said.heard = verdict["text"]
        if decision == "stop":
            await self.cube.barges.stop_everything("stop" if verdict["reason"] != "mute" else "mute")
        if decision == "stop" and verdict["reason"] != "mute":
            self.cube.log_heard(qid, heard, followup=followup, command="stop",
                           speaker=spk_done("stopped: a stop over its speech acts whoever says it"))
            broadcast(type="done", id=qid, command="stop")
            await self.cube.send(type="idle")
            return None
        if decision != "redirect" and enforce and action in ("borderline", "reject") \
                and verdict.get("by") != "echo" and (heard or "").strip() \
                and not nonspeech.opens_with_name(heard):
            # A doubtful voice goes ahead only if said to Sunday; a judge out of time is not a yes.
            # A name-first line skips this, as in not_said_to_it: the judge reads it as room talk.
            verdict = await directed(heard)
            if verdict is False or (verdict is None and followup):
                why = "not plainly his voice, and " + ("not said to Sunday" if verdict is False else "no verdict")
                await self.cube.hearing.ignore(qid, heard, followup, why, spk_done("ignored after the directed check"))
                return None
        if decision == "redirect":
            was = barge["question"]
            redirect_note = ("(He cut you off mid-answer to correct you. You were "
                             + (f"answering \"{was}\"" if was else "making an announcement")
                             + (f" and had got as far as: \"{barge['saying'][-300:]}\"" if barge["saying"] else "")
                             + ". Take what he says now as a correction of that, and answer what he actually means.)")
        return redirect_note

    async def take_turn(self, said: "HeardTurn", me, wake: dict | None, segment) -> bool:
        """These words are for Sunday: the newest question wins, and talk mode answers it when it is on.
        True when talk mode has answered."""
        qid, followup, heard, spk = said.qid, said.followup, said.heard, said.spk
        quiet, action, spk_why = said.quiet, said.action, said.spk_why
        t_end0, end_why0, t_text = said.t_end0, said.end_why0, said.t_text
        if quiet:
            # Nothing cleared it while the speaker talked, and it is answered: the held chime and ring,
            # late but not lost, and only now anything on the overlay.
            if wake and self.cube.vad is None:
                await self.cube.send(type="speech")
            broadcast(type="status", id=qid, text="Thinking", kind="thinking")
        # The talk went on: the answered turn before this one was the owner's.
        followed_up(spk)
        broadcast(type="heard", id=qid, text=heard)
        # The newest question is the only one worth answering: an older one still being
        # worked on, with nothing said yet, is dropped rather than answered late.
        me.heard_at = time.time()
        for t in list(self.cube.turns):
            if t is not me and getattr(t, "heard_at", 0) and not getattr(t, "spoke", False) \
                    and not getattr(t, "voiced", False):
                t.cut_cause = "superseded"
                t.cancel()
                inflight.pop(getattr(t, "heard", ""), None)
        me.heard = heard
        task("start", "q-" + qid, "Question", heard, "Thinking")
        notes.log("user", heard)
        twin_claim(qid, heard, self.cube.device)
        wait_feedback(heard)
        if talk.ends(heard):
            convo.end("he said goodbye")
            me.goodbye = True        # answered, and no window after it
        elif followup or talk.opens(heard):
            convo.engaged("he went on without its name" if followup else "he asked to talk")
        else:
            convo.touch()
        if talk_mode.mode != "local" and await self.cube.talk_turns.talk_turn(heard, qid, me, followup, spk, action, spk_why,
                                                              segment, t_end0, end_why0, t_text):
            return True
        return False

    async def turn(self, segment: np.ndarray, qid: str, followup: bool = False, playing: bool = False,
                   barge: dict | None = None, heard: str | None = None, began: float | None = None,
                   own_after: float | None = None, wake: dict | None = None, spk: dict | None = None,
                   pre_scored=None, spk_future=None):
        asyncio.current_task().qid = qid
        said = await self.cube.hearing.hear_turn(segment, qid, followup, playing, barge, heard, wake, spk, pre_scored, spk_future)
        t_text, heard = said.t_text, said.heard
        enforce, spk = said.enforce, said.spk
        action, spk_why, always, spk_done = said.action, said.spk_why, said.always, said.spk_done

        no_words = await self.cube.hearing.wordless(said, wake, segment)
        if no_words:
            log.info("dropped, no words (%s): %r", no_words, heard or "")
            self.cube.log_heard(qid, heard or "", followup=followup, discarded="no words: " + no_words,
                           speaker=spk_done("no words: " + no_words))
            if barge:
                await self.cube.barges.release_barge(barge, go_on("no words: " + no_words), heard or "", qid)
            await self.cube.dropped(qid)
            return

        if not enforce and action != "pass":
            spk_why = said.spk_why = f"shadow, would {'ignore' if action == 'reject' else 'judge the words'}: {spk_why}"
        # What any device was playing while the speaker talked: a transcript that is mostly that is its
        # own voice coming back through a mic, and is dropped whole, never answered.
        recent = said_lately((began if began is not None else self.cube.t_end - 10) - ECHO_LAG, self.cube, own_after)
        redirect_note = ""
        if barge:
            redirect_note = await self.turn_barge(said, barge, recent)
            if redirect_note is None:
                return
            heard = said.heard
        if not heard:
            spk_done("nothing heard")
            broadcast(type="idle", id=qid)
            await self.cube.send(type="idle")
            return
        if await self.cube.hearing.said_own_voice(said, barge, recent):
            return
        if not barge and not always and await self.cube.hearing.not_his_voice(said):
            return
        log.info("heard (%d ms to text): %s", (t_text - self.cube.t_end) * 1000, heard)
        if await self.cube.commands.said_talk_mode(said) or await self.cube.commands.said_always(said) or await self.cube.commands.said_voice(said) \
                or await self.cube.commands.said_overlay(said) or await self.cube.commands.said_command(said):
            return
        if await self.cube.hearing.not_said_to_it(said, wake, playing):
            return
        me = asyncio.current_task()
        if await self.take_turn(said, me, wake, segment):
            return

        await SpokenAnswer(self.cube, said, me, barge, segment, playing, redirect_note).run()
