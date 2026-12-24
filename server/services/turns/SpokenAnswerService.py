"""Sunday's own answer to a spoken turn, worked out and said."""

import asyncio
import re
import time

from constants.voices.VoiceConfig import FILLER_AFTER, last_turn, log, SPEAK_LIMIT, SPOKEN_WORD_CAP, WAIT_LINE_BY
from services.actions.TurnFileService import note_turn, whose_voice
from services.answers import FastAnswerService as fast
from services.answers.AgentAnswerService import brain
from services.answers.AskService import answer_parts
from services.answers.CodeAnswerService import by_code
from services.answers.QuickVoiceService import may_race, quick_checked, responder
from services.claude_sessions.AskSessionService import his_sessions
from services.claude_sessions.VoiceSessionService import free_thread, inflight, shared_context
from services.devices.CubeRegistryService import computer_playing
from services.events.TaskService import task
from services.outputs.SpeechOutService import broadcast, log_said, speech_log
from services.pictures.LiveNowService import with_now
from services.speakers.WhoseVoiceService import passive, stamped
from services.speech_gates.ReplyGateService import gated
from services.splits.SplitTurnService import may_split, split_refused, split_verdict, splitter
from services.turns.HeardTurnService import HeardTurn
from services.voices.VoiceModelService import notes, take_speakable, voice_rules, voiceprint
from services.waits.WaitGivenService import wait_lines
from utils.replies import BrevityUtility as brevity
from utils.spoken_forms.SpokenFormUtility import brief


class SpokenAnswer:
    """Sunday's own answer to one turn, worked out and said (the last part of CubeSession.turn)."""

    def __init__(self, cube, said: "HeardTurn", me, barge: dict | None, segment, playing: bool, redirect_note: str):
        self.cube, self.said, self.me, self.barge, self.segment = cube, said, me, barge, segment
        self.playing, self.redirect_note = playing, redirect_note
        self.qid, self.heard, self.spk = said.qid, said.heard, said.spk
        self.sentences, self.utt, self.speaker = cube.speaker.start_speaker(self.qid, self.heard, said.followup, me,
                                                                    said.t_end0)
        self.spoken = []
        self.held = None         # what was written but not yet spoken, once a reply runs long
        self.message = ""        # the assistant message being written now
        self.looking = asyncio.Event()      # set once the agent goes to a tool: it is looking something up
        self.tools, self.uses = [], {}      # every tool this turn ran, with what it was asked and what came back
        self.started = {"n": 0}  # tools the agent has started, known or not yet
        self.quick_said, self.parts = "", []

    async def run(self):
        self.hold = asyncio.create_task(self.filler())
        self.hold.add_done_callback(self.hold_done)
        try:
            question = self.question()
            self.thread = free_thread()
            if self.now_entry:
                self.tools.append(self.now_entry)
            await self.finish(await self.work_out(question))
        except asyncio.CancelledError:
            self.cut_off()
            raise
        except Exception as e:
            await self.failed(e)

    def question(self) -> str:
        """What the agent is asked: the speaker's words, with what it needs to know in front."""
        heard, qid, said, spk, redirect_note = self.heard, self.qid, self.said, self.spk, self.redirect_note
        question = shared_context(heard)
        if redirect_note:
            question = redirect_note + "\n\n" + question
        inflight[heard] = time.time()
        if self.cube.unsaid:
            question = (f"(Only this much of your last reply was spoken before asking if he wanted the rest: "
                        f"\"{self.cube.unsaid}\" If he wants more, carry on from there in the same short way.) {question}")
            self.cube.unsaid = None
        question, self.now_entry = with_now(question)
        # Whose words these were, for anything the answer sends, pays or deletes (action_gate).
        note_turn(qid, source="voice", heard=heard, device=self.cube.device, score=spk.get("score"), why=said.spk_why,
                  voice=whose_voice(spk, said.action))
        return question

    async def work_out(self, question: str) -> str:
        """The answer left to say to the question."""
        heard, qid, tools = self.heard, self.qid, self.tools
        collecting = asyncio.create_task(self.collect(question))
        # The quick voice races the agent: if it answers (no lookup needed, same gate), the agent's
        # turn is dropped.
        quick_q = stamped(question)
        quick = asyncio.create_task(responder.answer(quick_q)) if may_race(heard, self.redirect_note) else None
        # The split judge runs at the same time; a split is taken only while the agent has done
        # nothing but reads and no answer has begun.
        splitting = asyncio.create_task(splitter.judge(heard)) if may_split(heard, self.redirect_note) else None
        try:
            await self.race(collecting, quick, splitting, quick_q)
            if splitting is not None and not splitting.done():
                splitting.cancel()
            if self.parts:
                await self.say_parts(collecting, quick)
                answer = ""
            elif self.quick_said:
                # Said by the quick voice: the agent's turn on it is interrupted, not waited for.
                self.hold.cancel()
                collecting.cancel()
                answer = self.quick_said
            else:
                if quick is not None:
                    quick.cancel()
                answer = await collecting
        except BaseException:
            # Cut off, superseded or failed: the session's turn goes with it.
            collecting.cancel()
            for t in (quick, splitting):
                if t is not None:
                    t.cancel()
            raise
        if not self.quick_said and not self.parts:       # those answers have already passed the gate
            # Held to the clock the first sound is timed from, the way /ask holds it to its own wait:
            # a rewrite that would land past SPEAK_LIMIT is dropped for the line that claims nothing,
            # which is heard now instead of silence while the gate works on an answer it already has.
            asked_end = getattr(self.said, "t_end0", 0.0) or 0.0
            answer = await gated(answer, heard, tools, qid, self.collect, self.retrying, voice=True,
                                 deadline=asked_end + SPEAK_LIMIT if asked_end else None,
                                 answer_s=time.monotonic() - asked_end if asked_end else 0.0)
        return answer

    async def race(self, collecting, quick, splitting, quick_q: str):
        """The agent, the quick voice and the split judge side by side, until one of them has it.
        Left in self.parts or self.quick_said when it is not the agent."""
        qid, heard, tools, spoken = self.qid, self.heard, self.tools, self.spoken
        waiting = {collecting} | ({quick} if quick else set()) | ({splitting} if splitting else set())
        while True:
            done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
            if splitting is not None and splitting in done:
                waiting.discard(splitting)
                got = splitting.result()
                why_not = split_refused(collecting, tools, self.started["n"], self.now_entry,
                                        bool(spoken)) if got["parts"] else ""
                split_verdict(qid, got, bool(got["parts"]) and not why_not, why_not)
                if got["parts"] and not why_not:
                    self.parts = got["parts"]
                    break
                if not done - {splitting}:
                    continue
            if quick is None or quick not in done:
                break
            waiting.discard(quick)
            got = quick.result()
            if got["text"] and qid not in by_code:
                self.quick_said = await quick_checked(got["text"], heard, self.now_entry, qid, got["ms"], voice=True,
                                                      message=quick_q)
                if self.quick_said:
                    break
            else:
                log.info("quick voice on %s passed in %d ms (%s)", qid, got["ms"], got["why"] or "the agent answers")

    async def say_parts(self, collecting, quick):
        """Answer the several things the speaker asked for, each on its own."""
        # The agent's turn on the whole of it is let go; the parts run side by side, each said
        # as it comes back.
        self.hold.cancel()
        collecting.cancel()
        if quick is not None:
            quick.cancel()
        self.work = any(p["do"] == "work" for p in self.parts)
        outs = await answer_parts(self.parts, self.heard, self.qid, his_sessions, self.say_part)
        for o in outs:
            self.tools.extend((o or {}).get("tools") or [])

    async def say_part(self, text, kind, unsaid):
        """One part of a split request, said as it comes back. What was cut from it is left unsaid."""
        utt, spoken, qid, me, sentences = self.utt, self.spoken, self.qid, self.me, self.sentences
        if getattr(me, "cut_cause", ""):
            return
        if kind == "line" and not self.work:
            # Covers the wait, the way a lookup's line does; not part of the answer.
            if not spoken and not utt.get("_answered"):
                utt["filler"].append(text)
                await sentences.put(text)
                broadcast(type="status", id=qid, text=text, kind="filler")
            return
        await self.release(text, briefed=True)

    async def filler(self):
        # A slow lookup gets one wait line named from the running command (fast.waiting_line), so it
        # is true. Any answer not begun by WAIT_LINE_BY after the question ended gets a line by then:
        # the named one when a tool has one, else a plain one, so a lookup is never silent past 3 s.
        utt, spoken, heard, qid = self.utt, self.spoken, self.heard, self.qid
        sentences, tools, looking = self.sentences, self.tools, self.looking
        began = time.monotonic()
        by = (getattr(self.said, "t_end0", 0.0) or began) + WAIT_LINE_BY

        def left() -> float:
            return max(0.0, by - time.monotonic())
        # "Start a job: ..." in so many words is a job being started from the first moment.
        job = fast.asks_job(heard)
        if not job:
            try:
                await asyncio.wait_for(looking.wait(), left())
            except asyncio.TimeoutError:
                pass
        await asyncio.sleep(min(left(), max(0.0, FILLER_AFTER - (time.monotonic() - began))))
        # A short answer already being written is usually done in a moment; give it
        # that moment rather than covering it with a line.
        for _ in range(20):
            if spoken or not self.message or not left():
                break
            await asyncio.sleep(0.1)
        # The command is known a moment after the tool starts (its whole message).
        text = "Getting that started." if job else None
        for _ in range(0 if job else 8):
            text = next((x for e in reversed(tools) if (x := fast.waiting_line(e.split(" -> ")[0]))), None)
            if text or spoken or utt.get("_answered") or not left():
                break
            await asyncio.sleep(0.1)
        if not text:
            await asyncio.sleep(left())
            text = next((x for e in reversed(tools) if (x := fast.waiting_line(e.split(" -> ")[0]))), None) \
                or "Working on that."
        # Not once this answer has begun. An open mic or another answer still sounding only delays
        # the line: the speaker waits for both, and drops it unsaid if the answer is ready first.
        if spoken or utt.get("_answered"):
            log.info("wait line on %s not said: the answer %s first", qid,
                     "had begun" if spoken else "was ready")
        elif text:
            if self.cube.vad is not None or self.cube.voice.locked():
                log.info("wait line on %s queued behind %s", qid,
                         "an open mic" if self.cube.vad is not None else "another answer still sounding")
            # The true fact, with a lead-in that fits the question's tone and differs from the last one.
            text = wait_lines.vary(text, heard)
            wait_lines.said(text)
            speech_log({"kind": "wait", "at": time.time(), "qid": qid, "device": self.cube.device, "heard": heard,
                        "line": text})
            utt["filler"].append(text)
            await sentences.put(text)
            broadcast(type="status", id=qid, text=text, kind="filler")

    def hold_done(self, task: asyncio.Task):
        """Logs a wait line that died of an error, which nothing else awaits to see."""
        if not task.cancelled() and task.exception() is not None:
            log.warning("wait line on %s failed: %r", self.qid, task.exception())

    async def release(self, text, briefed: bool = False):
        """Speak the final answer, sentence by sentence, exactly once. briefed: already cut to
        what is said aloud (a part of a split request, by its own ask_text)."""
        utt, spoken, heard, qid, me, sentences = self.utt, self.spoken, self.heard, self.qid, self.me, self.sentences
        first = True
        utt["_answered"] = True       # a filler that has made no sound yet is never said now
        text = text.strip()
        if not spoken and self.held is None and not briefed:
            # The answer to a yes or no question is said as the word and a few words at most.
            # The rest is left unsaid; the speaker can ask for it.
            text, _ = brief(text, heard)
        # The first chunk goes at the earliest clause, since time to first audio is
        # the latency people hear; the rest one sentence at a time.
        lead, rest = take_speakable(text, True)
        chunks = ([lead] if lead else []) + [c for c in re.split(r"(?<=[.!?])\s+|\n+", rest) if c.strip()]
        utt["intended"] = (utt["intended"] + " " + text).strip()
        for chunk in chunks:
            chunk = voice_rules(chunk, first)
            if not chunk:
                continue
            # Hard rule: at most four sentences in a reply, whatever the model wrote.
            if utt.get("_nsent", 0) >= brevity.MAX_SENTENCES:
                break
            chunk = brevity.enforce(chunk, brevity.MAX_SENTENCES - utt.get("_nsent", 0))
            utt["_nsent"] = utt.get("_nsent", 0) + max(1, len(brevity.sentences(chunk)))
            broadcast(type="reply", id=qid, text=(" " if spoken or self.held else "") + chunk)
            if self.held is not None:
                self.held.append(chunk)
                utt["held"].append(chunk)
                continue
            if getattr(me, "cut_cause", ""):
                return
            me.spoke = True
            spoken.append(chunk)
            utt["sentences"].append(chunk)
            await sentences.put(chunk)
            first = False
            if len(" ".join(spoken).split()) >= SPOKEN_WORD_CAP:
                # Long enough to stop being a conversation: finish this sentence,
                # keep the rest, and offer it instead of reading it all out.
                self.held = []

    async def collect(self, prompt: str) -> str:
        """Run one message through the Sunday session and return its final answer (brain)."""
        qid = self.qid

        def follow(kind, delta, writing, answered):
            self.message = writing
            if kind == "tool":
                self.started["n"] += 1
                self.looking.set()
                broadcast(type="status", id=qid, text=TOOL_LABELS.get(delta, "Working"), kind="tool")
                task("update", "q-" + qid, status=TOOL_LABELS.get(delta, "Working"))
        try:
            return await brain(self.thread, prompt, qid, self.tools, self.uses, follow)
        finally:
            self.message = ""

    def retrying(self):
        # Quiet while it works it out again: no filler, but the popups keep showing work.
        self.hold.cancel()
        broadcast(type="status", id=self.qid, text="Rewriting the answer", kind="retry")
        task("update", "q-" + self.qid, status="Working")

    async def finish(self, answer: str):
        """Say the answer, then what is written down once all of it is out."""
        said, spk, qid, heard = self.said, self.spk, self.qid, self.heard
        me, utt, spoken, sentences = self.me, self.utt, self.spoken, self.sentences
        # The answer is decided: no filler goes in front of it from here.
        self.hold.cancel()
        t_ready = time.monotonic()
        if answer.strip():
            await self.release(answer)
        if self.held and " ".join(self.held).strip():
            utt["sentences"].append("Want the rest?")
            await sentences.put("Want the rest?")
            self.cube.unsaid = "".join(spoken).strip()
        self.hold.cancel()
        task("update", "q-" + qid, status="Answering")
        await sentences.put(None)
        await self.speaker
        # The stopwatch: every spoken turn's steps from the speaker's last word, in the speech log.
        stopwatch = self.cube.speaker.stopwatch(qid, heard, utt, said.t_end0, said.t_text, t_ready, said.end_why0,
                                        "split" if self.parts else "quick" if self.quick_said else "code" if qid in by_code else "agent")
        log.info("stopwatch %s: text %s ms, first sound %s ms, answer %s ms (%s)%s", qid, stopwatch["text_ms"],
                 stopwatch["first_sound_ms"], stopwatch["answer_ms"], stopwatch["by"],
                 f", said first: {stopwatch['waiting_line']!r}" if stopwatch["waiting_line"] else "")
        reply = "".join(spoken).strip()
        if utt.get("suppressed"):
            # Only what went out: a line the repeat guard refused was never said, and a reply
            # it refused whole is silence, with no follow-up window after it.
            reply = "".join(c for c in spoken if c in utt["sentences"]).strip()
        log_said(utt)
        broadcast(type="done", id=qid)
        task("end", "q-" + qid)
        notes.log("assistant", reply if reply or not utt.get("suppressed")
                  else "[said nothing: all of it repeated what he had just heard]")
        last_turn["heard"] = heard
        inflight.pop(heard, None)
        if reply and not self.barge and self.segment is not None and spk.get("emb") is not None \
                and (spk.get("speech_s") or 0) >= 1.0 and said.action != "reject" \
                and (voiceprint.centroid is not None or not (self.playing or computer_playing())):
            # Answered: the speaker's, if a follow-up comes and it sounds like the same voice (with a
            # computer playing, only once there is a voiceprint to check it against).
            passive["pending"] = {"answered_at": time.time(), "spk": spk,
                                  "meta": {"device": self.cube.device, "seconds": spk.get("speech_s"), "text": heard,
                                           "score": spk.get("score")}}
        await self.cube.mic.follow_up(me, reply)

    def cut_off(self):
        """The turn was cancelled: what was said of it is written down."""
        qid, heard, me, utt, spoken = self.qid, self.heard, self.me, self.utt, self.spoken
        inflight.pop(heard, None)
        self.hold.cancel()
        self.speaker.cancel()
        cause = getattr(me, "cut_cause", "") or "disconnect"
        log_said(utt, cause)
        if cause == "superseded" and not spoken:
            log.info("dropped a stale answer to: %s", heard)
            notes.log("assistant", "[superseded by a newer question, not answered]")
        else:
            notes.log("assistant", "".join(spoken).strip() + " [interrupted]")
        broadcast(type="done", id=qid, interrupted=True, cause=cause)
        task("end", "q-" + qid)

    async def failed(self, e: Exception):
        """The turn failed: the device and the popups are told."""
        qid, heard, utt = self.qid, self.heard, self.utt
        inflight.pop(heard, None)
        self.hold.cancel()
        self.speaker.cancel()
        log.exception("turn failed")
        log_said(utt, "error")
        broadcast(type="done", id=qid, error=str(e)[:200])
        task("end", "q-" + qid)
        await self.cube.send(type="error", text=str(e)[:200])


TOOL_LABELS = {
    "Bash": "Running a command", "WebSearch": "Searching the web", "WebFetch": "Reading a page",
    "Read": "Reading a file", "Grep": "Searching files", "Glob": "Searching files",
    "Edit": "Editing a file", "Write": "Writing a file", "Task": "Starting a helper", "Agent": "Starting a helper",
}
