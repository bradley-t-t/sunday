"""One device's speaker: sentences in, sound out."""

import asyncio
import contextlib
import json
import time
from typing import TYPE_CHECKING

from constants.voices.VoiceConfig import BOOT, last_turn, log, OTHER_MIC_WAIT, OUT_RATE, spawn
from services.devices.CubeRegistryService import others_listening, sounding, TRIGGER_SAID, viewers
from services.modes import TalkModeService as talk
from services.outputs.SpeechOutService import _seqs, broadcast, speech_log, talk_mode, utterance, vet_line
from utils.replies.SpokenReplyUtility import clauses, pause_between, PAUSE_SENTENCE, speakable
from utils.voices.LoudnessUtility import envelope, ENVELOPE_STEP, quiet_tail
from services.voices.VoiceStreamService import eleven, prefetched, prefetched_stream, tts_stream
from utils.spoken_forms import SpokenFormUtility as spoken

if TYPE_CHECKING:
    from services.cubes.CubeSessionService import CubeSession


class Speaking:
    """Where one run of CubeSession.speak has got to."""

    def __init__(self, turn, qid: str | None, utt: dict | None):
        self.turn, self.qid, self.utt = turn, qid, utt
        self.holding = False     # the speaker is held
        self.said = False        # some of it has been sent to play
        self.before = ""         # the sentence said just before, in this answer
        self.last_tail = 0.0     # the silence the last clip sent ended on


class CubeSpeaker:
    """Speaks on one device, one answer at a time."""

    def __init__(self, cube):
        self.cube = cube

    def start_speaker(self, qid, heard: str, followup: bool, me, asked_end: float = 0.0) -> tuple:
        """(the queue an answer's sentences go into, its utterance record, the task saying them).
        asked_end: when this turn's question ended (said.t_end0), the clock its first sound is timed from."""
        sentences: asyncio.Queue = asyncio.Queue()
        utt = utterance(qid, "followup" if followup else "reply", heard, me.heard_at)
        utt["device"] = self.cube.device
        utt["_asked_end"] = asked_end
        me.utt = utt
        speaker = asyncio.create_task(self.speak(sentences, qid, utt))
        speaker.turn = me
        return sentences, utt, speaker

    def stopwatch(self, qid, heard: str, utt: dict, t_end0: float, t_text: float, t_ready, end_check: str,
                  by: str, **extra) -> dict:
        """A spoken turn's steps from the last word, into the speech log."""
        ms = lambda t: int((t - t_end0) * 1000) if t else None   # noqa: E731
        rec = {"kind": "timing", "at": time.time(), "qid": qid, "device": self.cube.device, "heard": heard,
               "text_ms": ms(t_text), "first_sound_ms": ms(utt.get("_first")), "answer_ms": ms(t_ready),
               "by": by, "waiting_line": (utt.get("filler") or [""])[0], "end_check": end_check, **extra}
        speech_log(rec)
        return rec

    async def speak_said(self, line: "Speaking", chunk) -> bool:
        """Play a talk-brain audio stretch through the normal speaker path, unvetted since it is already
        sound. Returns whether anything played."""
        utt, qid = line.utt, line.qid
        stream = chunk.audio()
        pcm = await anext(stream, b"")
        if not pcm:
            return False
        if not line.holding:
            while self.cube.live().vad is not None:      # never into an open mic
                await asyncio.sleep(0.2)
            await self.cube.voice.acquire()
            line.holding = True     # from here a cancel gives the speaker back (finally)
            await self.begin_speech(line.turn, utt, qid, talk_mode.mode)
        seq = next(_seqs)
        await self.cube.speech(json.dumps({"type": "sentence", "text": "", "seq": seq, "boot": BOOT}), seq)
        began = max(time.monotonic(), self.cube.live().play_until)
        while pcm:
            dev = await self.play(pcm, seq, qid)
            if utt is not None:
                dev.last_utt = utt
            chunk.played += len(pcm)
            pcm = await anext(stream, b"")
        text = chunk.text.strip()
        dev = self.cube.live()
        dev.timeline.append((began, dev.play_until, text))
        if TRIGGER_SAID.search(text.lower()):
            dev.trigger_until = dev.play_until + 1.0
        await self.cube.speech(json.dumps({"type": "clause_end", "seq": seq}), seq)
        await self.cube.speech(json.dumps({"type": "sentence_end", "seq": seq}), seq)
        if utt is not None:
            utt["_sent"].append((text, "sentence", dev.play_until))
        return True

    async def spoken(self, qid: str, until: float):
        """Tell the popups when this query's reply has finished playing on the cube, or
        was cut off."""
        sounding[qid] = sounding.get(qid, 0) + 1
        try:
            while (left := min(until, self.cube.live().play_until) - time.monotonic()) > 0:
                await asyncio.sleep(min(left, 0.5))
        finally:
            sounding[qid] -= 1
            if sounding[qid] <= 0:
                sounding.pop(qid, None)
        broadcast(type="spoken", id=qid)

    async def hush(self, seconds: float, seq: int):
        """A pause in what the cube plays, sent as silence in the same stream."""
        if seconds < 0.02:
            return
        await self.play(bytes(int(seconds * OUT_RATE) * 2), seq)

    async def play(self, pcm: bytes, seq, qid=None) -> "CubeSession":
        """Sends sentence seq and advances the playback clock (the cube never reports the end).
        Returns the cube's connection now. qid: whose speech, for the popups; a pause has none."""
        for i in range(0, len(pcm), 8192):
            await self.cube.speech(pcm[i:i + 8192], seq)
        dev = self.cube.live()
        now = time.monotonic()
        starts = max(now, dev.play_until)
        dev.play_until = starts + len(pcm) / (OUT_RATE * 2)
        self.cube.box.ends[seq] = dev.play_until
        if qid and viewers:
            with contextlib.suppress(Exception):     # never in the way of the audio itself
                broadcast(type="envelope", id=qid, step=ENVELOPE_STEP, v=envelope(pcm),
                          **{"in": round(starts - now, 3)})
        return dev

    async def begin_speech(self, turn, utt: dict | None, qid, how: str = ""):
        """The speaker is taken: the stopwatch's first sound, and speak_start to the cube."""
        if turn:
            turn.talking = True
            turn.voiced = True
        # Timed from this turn's last word, never self.cube.t_end: that moves with every later listen,
        # barge-in and announcement, so it reads seconds short. Speech with no question is untimed.
        asked_end = (utt or {}).get("_asked_end") or 0.0
        if asked_end:
            ms = int((time.monotonic() - asked_end) * 1000)
            last_turn.update(at=time.time(), latency_ms=ms)
            log.info("audio %d ms after end of speech%s", ms, f" ({how})" if how else "")
        else:
            log.info("audio for unprompted speech%s", f" ({how})" if how else "")
        if utt is not None:
            utt.setdefault("_first", time.monotonic())
        await self.cube.speech(json.dumps({"type": "speak_start", "rate": OUT_RATE}))
        broadcast(type="speaking", id=qid, device=self.cube.device, ear=self.cube.ear)

    async def let_go(self, turn):
        """Give the speaker back: speak_end to the cube."""
        await self.cube.speech(json.dumps({"type": "speak_end"}))
        if turn:
            turn.talking = False
        self.cube.voice.release()

    async def speak(self, sentences: asyncio.Queue, qid: str | None = None, utt: dict | None = None):
        """Speak sentences as they arrive, holding the speaker only while there is something to say and
        never while someone talks, so another question can go first."""
        me = asyncio.current_task()
        turn = getattr(me, "turn", None)
        qid = qid or getattr(turn, "qid", None)
        line = Speaking(turn, qid, utt)
        try:
            while (chunk := await sentences.get()) is not None:
                if isinstance(chunk, talk.Said):
                    # The talk brain's own speech: sound it made, not words to voice here.
                    played = await self.speak_said(line, chunk)
                    line.said = line.said or played
                    if line.holding and sentences.empty():
                        await self.let_go(turn)
                        line.holding = False
                    continue
                await self.speak_line(line, chunk, sentences)
            if line.holding:
                await self.cube.speech(json.dumps({"type": "speak_end"}))
        finally:
            if line.holding:
                if turn:
                    turn.talking = False
                self.cube.voice.release()
            if line.said and qid:
                spawn(self.spoken(qid, self.cube.live().play_until))
        if not self.cube.turns - {turn} and self.cube.live().vad is None:
            await self.cube.send(type="idle")
            broadcast(type="idle")

    async def speak_line(self, line: "Speaking", chunk, sentences: asyncio.Queue):
        """One sentence of the answer, vetted and then played a piece at a time."""
        utt = line.utt
        text = speakable(chunk)
        if not text:
            return
        # The repeat guard: a line that repeats what the listener has already heard is never said,
        # whichever path sent it. First the free check, before any voice is made for it.
        if not await vet_line(chunk, text, utt, self.cube.device, final=False):
            return
        # The voice is given the line the way a person says it (SpokenFormUtility.py); the guard,
        # the logs and the events keep it as written.
        said_text = spoken.form(text)
        # ElevenLabs phrases a whole sentence better and streams it fast; Kokoro makes a piece
        # before playing any, so it gets one clause at a time.
        pieces = [said_text] if not eleven.unavailable() else clauses(said_text)
        cursor = 0
        seq = None
        vetted = refused = False
        for n, piece in enumerate(pieces):
            # Made while the cube is still playing the piece before it. ElevenLabs
            # arrives in chunks and each goes to the cube as it lands; the local voice in one.
            at = max(said_text.find(piece, cursor), 0)
            cursor = at + len(piece)
            audio = prefetched_stream(piece) if piece == said_text and piece in prefetched \
                else tts_stream(piece, said_text, at, line.before)
            continuing = line.holding and n == 0
            pcm = await anext(audio, b"")
            if not pcm:
                continue
            if not line.holding:
                # Wait rather than play into an open mic; a late answer also waits for a newer
                # question's answer.
                await self.wait_to_speak(utt)
                if utt is not None and chunk in utt.get("filler", ()) and utt.get("_answered"):
                    # The answer was ready before the filler made a sound: it is never said.
                    with contextlib.suppress(Exception):
                        await audio.aclose()
                    refused = True
                    break
                vetted = True
                refused = await self.take_speaker(line, chunk, text)
            elif not vetted:
                vetted = True
                refused = not await vet_line(chunk, text, utt, self.cube.device)
            if refused:
                with contextlib.suppress(Exception):
                    await audio.aclose()
                break
            if seq is None:
                seq = next(_seqs)
            following = pieces[n + 1] if n + 1 < len(pieces) else None
            await self.play_piece(line, piece, following, pcm, audio, seq, continuing)
        if refused:
            # Not a sound of it went out. The speaker goes back if nothing else is ready.
            if line.holding and sentences.empty():
                await self.let_go(line.turn)
                line.holding = False
            return
        if seq is not None:
            # The cube plays a sentence it holds whole, and drops one it lost half of.
            await self.cube.speech(json.dumps({"type": "sentence_end", "seq": seq}), seq)
        line.before = said_text
        if utt is not None:
            utt["_sent"].append((text, "filler" if chunk in utt["filler"] else "sentence",
                                 self.cube.live().play_until))
        if sentences.empty():
            # Nothing more ready: give the speaker back while the rest is worked out.
            await self.let_go(line.turn)
            line.holding = False

    async def wait_to_speak(self, utt: dict | None):
        """Holds an answer back while the speaker must stay quiet."""
        since = time.monotonic()
        while self.cube.live().vad is not None or (others_listening(self.cube.live()) and
                                              time.monotonic() - since < OTHER_MIC_WAIT) \
                or (utt is not None and "_wait" in utt and utt["_wait"]()):
            await asyncio.sleep(0.2)

    async def take_speaker(self, line: "Speaking", chunk, text: str) -> bool:
        """Take the speaker and check the line a last time. True when the line is refused."""
        await self.cube.voice.acquire()
        line.holding = True     # from here a cancel gives the speaker back (finally)
        # Then the deciding check, with the speaker held and just before the
        # first sound, against everything really said by now on every speaker.
        refused = not await vet_line(chunk, text, line.utt, self.cube.device)
        if refused:
            line.holding = False
            self.cube.voice.release()
        else:
            await self.begin_speech(line.turn, line.utt, line.qid)
        return refused

    async def play_piece(self, line: "Speaking", piece: str, following: str | None, pcm: bytes, audio, seq: int,
                         continuing: bool):
        """Play one clause as its audio arrives."""
        # Tell the cube what it is about to say, so its own "Sunday" or "stop" is never taken for the speaker's.
        await self.cube.speech(json.dumps({"type": "sentence", "text": piece, "seq": seq, "boot": BOOT}), seq)
        if continuing:
            # The pause between two sentences of one answer, less any the cube has
            # already sat through waiting for this one.
            waited = max(0.0, time.monotonic() - self.cube.live().play_until)
            await self.hush(PAUSE_SENTENCE - line.last_tail - waited, seq)
        tagged = bool(TRIGGER_SAID.search(piece.lower()))
        began = max(time.monotonic(), self.cube.live().play_until)
        tail = 0.0
        while pcm:
            tail = quiet_tail(pcm, tail)
            dev = await self.play(pcm, seq, line.qid)
            if tagged:
                # Another device's wake word can hear this one say "Sunday".
                dev.trigger_until = dev.play_until + 1.0
            line.said = True
            if line.utt is not None:
                dev.last_utt = line.utt
            pcm = await anext(audio, b"")
        if following is not None:
            await self.hush(pause_between(piece, following) - tail, seq)
        line.last_tail = tail
        # When each clause plays, so what the open ear hears can be checked against it.
        self.cube.live().timeline.append((began, self.cube.live().play_until, piece))
        await self.cube.speech(json.dumps({"type": "clause_end", "seq": seq}), seq)
