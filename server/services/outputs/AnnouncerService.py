"""Announcements and late answers on one device."""

import asyncio
import time

from services.outputs.SpeechOutService import broadcast, guard, late_busy, LateItem, log_said, queued, utterance
from services.repeats import RepeatGuardService as repeats


class Announcer:
    """Says what no question asked for, and the answers that came back late."""

    def __init__(self, cube):
        self.cube = cube

    async def announce(self, text: str, qid: str, source: str = "say", since: float | None = None):
        """Speak an announcement the popups already know by qid. since: where the repeat guard starts
        comparing (repeat_guard.since_for)."""
        me = asyncio.current_task()
        me.qid = qid
        self.cube.announcing.add(me)
        utt = utterance(qid, source)
        utt["device"] = self.cube.device
        utt["intended"] = text
        utt["since"] = since if since is not None else repeats.since_for(guard, source, time.time())
        me.utt = utt
        self.cube.t_end = time.monotonic()
        try:
            await self.cube.speaker.speak(queued(utt, text), qid, utt)
            log_said(utt)
        except asyncio.CancelledError:
            log_said(utt, getattr(me, "cut_cause", "") or "disconnect")
            raise
        finally:
            self.cube.announcing.discard(me)
            broadcast(type="done", id=qid)

    async def say_late(self, item: "LateItem") -> str:
        """Say a late answer and follow it to the end. Returns "heard", "repeat", "stop", or why it wasn't
        heard, in which case none of it counts as said."""
        me = asyncio.current_task()
        me.qid = item.qid
        self.cube.announcing.add(me)
        utt = utterance(item.qid, item.source, item.about, item.asked or 0.0)
        utt.update(device=self.cube.device, intended=item.text, since=item.since, late_try=item.tries,
                   came=list(item.came))
        # Up to its first sound it also waits for a newer question to be answered.
        waited = time.monotonic()
        utt["_wait"] = lambda: bool(late_busy(waited))
        me.utt = utt
        self.cube.t_end = time.monotonic()
        why = ""
        try:
            await self.cube.speaker.speak(queued(utt, item.text), item.qid, utt)
            began = utt.get("_first")
            if began is None:
                log_said(utt)
                return "repeat"
            while True:
                dev = self.cube.live()
                now = time.monotonic()
                if dev.turned_down >= began:
                    why = f"{dev.turned_down_why} {dev.turned_down - began:.1f} s in"
                elif dev.vad is not None and dev.words_ok:
                    why = f"he spoke to it {now - began:.1f} s in"
                elif self.cube.lost_at >= began or dev.lost_at >= began or not dev.is_open():
                    why = "its link dropped"
                elif now >= dev.play_until and not dev.sounding or now > dev.play_until + 10:
                    break
                if why:
                    break
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            cause = getattr(me, "cut_cause", "") or "disconnect"
            log_said(utt, cause, unheard=True)
            broadcast(type="done", id=item.qid, interrupted=True, cause=cause)
            return "stop" if cause in ("stop", "mute") else f"cut off ({cause})"
        finally:
            self.cube.announcing.discard(me)
        if why:
            log_said(utt, "talked over: " + why, unheard=True)
            broadcast(type="done", id=item.qid, interrupted=True, cause="talked over")
            return why
        log_said(utt)
        broadcast(type="done", id=item.qid)
        return "heard"
