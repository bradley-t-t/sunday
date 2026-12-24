"""A turn answered by the talk brain."""

import asyncio
import contextlib
import time

from constants.profiles import OwnerConfig as owner_config
from constants.voices.VoiceConfig import last_turn, log, spawn
from services.actions.TurnFileService import note_turn, whose_voice
from services.answers.AskService import ask_text
from services.claude_sessions.VoiceSessionService import free_thread
from services.conversations import HistoryService as history
from services.events.TaskService import task
from services.follow_ups.LateAnswerService import tell_late
from services.modes import TalkModeService as talk
from services.modes.TalkSwitchService import convo
from services.outputs.SpeechOutService import broadcast, log_said, talk_brains, talk_mode
from services.pictures.LiveNowService import live_now
from services.speakers.WhoseVoiceService import turns_since
from services.voices.VoiceModelService import notes
from utils.environments.EnvironmentUtility import env_float

TALK_TOOL_WAIT = env_float("VOICE_TALK_TOOL_WAIT", 45)   # past this, Claude's answer is said when it lands


class TalkAnswer:
    """The talk brain's answer so far (CubeSession.talk_turn)."""

    def __init__(self, qid: str, me, sentences: asyncio.Queue, utt: dict):
        self.qid, self.me, self.sentences, self.utt = qid, me, sentences, utt
        self.stretches: list = []          # talk.Said, one per stretch of its speech
        self.current, self.t_ready = None, None

    def close_all(self):
        for st in self.stretches:
            st.close()


class TalkTurn:
    """Answers through the talk brain, with Claude as its tool."""

    def __init__(self, cube):
        self.cube = cube

    async def talk_turn(self, heard: str, qid: str, me, followup: bool, spk: dict, action: str, spk_why: str,
                        segment, t_end0: float, end_why0: str, t_text: float) -> bool:
        """Answer through the talk brain (TalkModeService.py). False before any sound when it can't be had,
        so the local answer path takes over."""
        brain = talk_brains.get(talk_mode.mode)
        if brain is None:
            return False
        if why := brain.unavailable():
            log.info("talk: %s can't be had (%s); Sunday answers", brain.name, why)
            return False
        # Whose words these were, for anything Claude's answer sends, pays or deletes (action_gate).
        note_turn(qid, source="voice", heard=heard, device=self.cube.device, score=spk.get("score"), why=spk_why,
                  voice=whose_voice(spk, action))
        sentences, utt, speaker = self.cube.speaker.start_speaker(qid, heard, followup, me, t_end0)
        answer = TalkAnswer(qid, me, sentences, utt)
        tools_ran: list = []          # (name, args, what it was told)
        audio = talk.pcm16(segment) if segment is not None and len(segment) else None

        async def run_tool(name, args):
            out = await self.talk_tool(name, args, heard, qid, me)
            tools_ran.append((name, args, out))
            return out

        rules = talk.instructions(owner_config.render, "a computer's microphone" if self.cube.ear else "the speaker cube", live_now(),
                                  history.just_before(turns_since(history.WITHIN)[-24:], heard, 6))

        try:
            async with contextlib.aclosing(brain.turn(audio=audio, text=heard, instructions=rules,
                                                      run_tool=run_tool, wait_played=self.played_out)) as stream:
                async for ev in stream:
                    await self.talk_event(ev, answer)
        except talk.Unavailable as e:
            answer.close_all()
            speaker.cancel()
            log.info("talk: %s couldn't answer (%s); Sunday answers", brain.name, e)
            return False
        except asyncio.CancelledError:
            answer.close_all()
            speaker.cancel()
            cause = getattr(me, "cut_cause", "") or "disconnect"
            log_said(utt, cause)
            notes.log("assistant", " ".join(st.text.strip() for st in answer.stretches).strip() + " [interrupted]")
            broadcast(type="done", id=qid, interrupted=True, cause=cause)
            task("end", "q-" + qid)
            raise
        except Exception as e:
            answer.close_all()
            log.warning("talk: %s failed mid-answer: %s", brain.name, f"{type(e).__name__}: {e}"[:200],
                        exc_info=True)
            if not any(st.played for st in answer.stretches):
                said = getattr(me, "talk_said", "")
                if not said:
                    speaker.cancel()
                    return False
                # Claude has answered and the brain never said it: Sunday says it in its own voice.
                utt["sentences"].append(said)
                await sentences.put(said)
                answer.stretches.append(type("Line", (), {"text": said, "played": 1})())
        await sentences.put(None)
        await speaker
        reply = " ".join(st.text.strip() for st in answer.stretches if st.text.strip()).strip()
        stopwatch = self.cube.speaker.stopwatch(qid, heard, utt, t_end0, t_text, answer.t_ready, end_why0, brain.name,
                                   tools=[name for name, _, _ in tools_ran])
        log.info("stopwatch %s: text %s ms, first sound %s ms (%s%s)", qid, stopwatch["text_ms"],
                 stopwatch["first_sound_ms"], brain.name, ", asked Claude" if tools_ran else "")
        utt["intended"] = reply
        log_said(utt)
        broadcast(type="done", id=qid)
        task("end", "q-" + qid)
        notes.log("assistant", reply or "[said nothing]")
        last_turn["heard"] = heard
        await self.cube.mic.follow_up(me, reply)
        return True

    async def talk_event(self, ev: tuple, answer: "TalkAnswer"):
        """One thing the talk brain sent: its speech starting, sound, words, the end of a stretch, or a tool."""
        if ev[0] == "start":
            answer.current = talk.Said()
            answer.stretches.append(answer.current)
            answer.me.spoke = True
            await answer.sentences.put(answer.current)
        elif ev[0] == "audio" and answer.current is not None:
            answer.t_ready = answer.t_ready or time.monotonic()
            answer.current.feed(ev[1])
        elif ev[0] == "text" and answer.current is not None:
            lead = " " if not answer.current.text and len(answer.stretches) > 1 else ""
            answer.current.text += ev[1]
            # Kept current as it is written, so a barge-in knows what it was saying
            # (barge_context) and its own voice coming back is known for what it is.
            answer.utt["intended"] += lead + ev[1]
            broadcast(type="reply", id=answer.qid, text=lead + ev[1])
        elif ev[0] == "end" and answer.current is not None:
            answer.current.close()
            if answer.current.text.strip():
                answer.utt["sentences"].append(answer.current.text.strip())
            answer.current = None
        elif ev[0] == "tool":
            status = "Working on it" if ev[1] == "sunday" else "Wrapping up"
            broadcast(type="status", id=answer.qid, text=status, kind="tool")
            task("update", "q-" + answer.qid, status=status)

    async def played_out(self):
        # Its next words wait until the last ones have played out.
        for _ in range(600):
            if time.monotonic() >= self.cube.live().play_until - 0.2:
                return
            await asyncio.sleep(0.05)

    async def talk_tool(self, name: str, args: dict, heard: str, qid: str, me) -> str:
        """The talk brain's tools. `sunday` runs the full answer path (ask_text); an answer not in by
        TALK_TOOL_WAIT is said later as a late answer."""
        if name == "end_conversation":
            convo.end("he said he was done")
            me.goodbye = True
            return "ok"
        if name != "sunday":
            return f"There is no tool named {name}."
        request = " ".join(str(args.get("request") or heard).split())[:2000] or heard
        log.info("talk: %s asks Claude: %s", talk_mode.mode, request[:160])
        work = asyncio.ensure_future(ask_text(request, free_thread(), qid))
        try:
            out = await asyncio.wait_for(asyncio.shield(work), TALK_TOOL_WAIT)
        except asyncio.TimeoutError:
            asked = time.time()

            def landed(t):
                if not t.cancelled() and not t.exception() and (said := (t.result() or {}).get("said")):
                    spawn(tell_late(request, said, asked))
            work.add_done_callback(landed)
            return "Still working on it. The answer will be said on its own when it lands; tell him you're on it."
        except asyncio.CancelledError:
            work.cancel()
            raise
        except Exception as e:
            log.warning("talk: Claude's answer failed: %s", e, exc_info=True)
            return "That couldn't be done just now."
        said, unsaid = (out.get("said") or "").strip(), (out.get("unsaid") or "").strip()
        me.talk_said = said
        if out.get("error"):
            return "That couldn't be done just now."
        return (said or "There's nothing to say about that.") + (f" (More, only if he asks: {unsaid})" if unsaid else "")
