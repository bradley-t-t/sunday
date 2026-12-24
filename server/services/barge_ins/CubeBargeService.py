"""Talking over Sunday on one device: what was being said, and turning it down, cutting it or letting it go on."""

import asyncio
import time

from constants.voices.VoiceConfig import log
from services.barge_ins import BargeInService as bargein
from services.devices.CubeRegistryService import cubes
from services.outputs.SpeechOutService import speech_log


class CubeBarge:
    """What to do with the devices talking when someone talks over them."""

    def __init__(self, cube):
        self.cube = cube

    def barge_context(self, devices: list) -> dict:
        tasks = [(d, t) for d in devices for t in d.saying_now()]
        utts = [getattr(t, "utt", None) or {} for _, t in tasks]
        # All sent and still playing on the device: what it is saying is its last utterance.
        utts += [d.last_utt for d in devices if d.last_utt and d.play_until > time.monotonic()
                 and not any(x is d for x, _ in tasks)]
        return {"at": time.time(), "devices": devices, "tasks": tasks, "early": "",
                "question": " / ".join(u.get("question", "") for u in utts if u.get("question")),
                "saying": " ".join((u.get("intended") or " ".join(u.get("sentences", []))) for u in utts).strip(),
                "talking": [{"qid": getattr(t, "qid", None), "device": d.device, "source": (getattr(t, "utt", None)
                             or {}).get("source", "")} for d, t in tasks]}

    async def stop_everything(self, why: str):
        """Cancel every answer and announcement on every device, not just what seems to be playing, so
        nothing more is sent after a stop."""
        me = asyncio.current_task()
        everyone = list(dict.fromkeys([self.cube] + list(cubes)))
        cut = [(d, t) for d in everyone for t in list(d.turns) + list(d.announcing) if t is not me and not t.done()]
        log.info("%s: silencing %s; cancelling %d answer(s) and announcement(s)", why,
                 ", ".join(d.device for d in everyone), len(cut))
        await self.silence(everyone, "stop", cut)

    async def silence(self, devices: list, cause: str, tasks=()):
        """Stop at once: every answer and announcement speaking on these devices."""
        for _, t in tasks:
            if not t.done():
                t.cut_cause = cause
                t.cancel()
        for dev in devices:
            dev.barges.cut_off(cause)
            await dev.send(type="stop_audio")
            dev.play_until = time.monotonic()

    async def release_barge(self, barge: dict, verdict: dict, heard: str, qid) -> str:
        """Act on a barge-in decision and log it: "stop" silences, "redirect" cuts what was
        being said so the speaker's correction is answered, "continue" puts the volume back."""
        if self.cube.barge is barge:
            self.cube.barge = None
        devices = list(dict.fromkeys(barge["devices"] + [self.cube]))
        alive = [(d, t) for d, t in barge["tasks"] if not t.done()]
        decision = verdict["decision"]
        speech_log({"kind": "barge", "at": time.time(), "qid": qid, "device": self.cube.device, "text": heard,
                    "decision": decision, "reason": verdict.get("reason", ""), "by": verdict.get("by", ""),
                    "ms": verdict.get("ms", 0), "echo_words": verdict.get("echo", 0), "talking": barge["talking"], "question": barge["question"],
                    "saying": barge["saying"][-300:], "still_talking": [d.device for d in devices if d.is_talking()],
                    "after_s": round(time.time() - barge["at"], 2), "wake": not barge.get("over")})
        log.info("barge-in %s (%s, by %s in %d ms): %s", decision.upper(), verdict.get("reason", ""),
                 verdict.get("by", ""), verdict.get("ms", 0), heard or "(nothing)")
        if decision == "stop":
            await self.silence(devices, "stop", alive)
            return decision
        if decision == "redirect":
            for _, t in alive:
                t.cut_cause = "redirect"
                t.cancel()
            for dev in devices:
                if any(d is dev for d, _ in alive) or (dev.play_until > time.monotonic() and not dev.voice.locked()):
                    await dev.send(type="stop_audio")
                    dev.play_until = time.monotonic()
            if alive:
                # Let what was cut record itself, so the correction is answered knowing it.
                await asyncio.wait([t for _, t in alive], timeout=3)
        for dev in devices:
            await dev.send(type="duck", on=False)
        return decision

    def cut_off(self, cause: str) -> list:
        """Stop every answer that is speaking and every announcement, recording why."""
        talking = [t for t in self.cube.turns if getattr(t, "talking", False)] + list(self.cube.announcing)
        for t in talking:
            t.cut_cause = cause
            t.cancel()
        return talking

    async def barge_volume(self, barge: dict, text: str):
        """Woken while another device talks: restore that device's volume while only its voice is heard,
        and duck it again once the speaker's words show up."""
        rest, _ = bargein.strip_echo(text, barge["saying"])
        his = bargein.his_words(rest, barge["saying"])
        if not his and time.time() - barge["at"] > 1.5 and not barge.get("unducked"):
            barge["unducked"] = True
            log.info("barge-in on %s: only %s's voice so far, full volume while it listens", self.cube.device,
                     ", ".join(d.device for d in barge["devices"]))
            for d in barge["devices"]:
                if not any(c.over_seg is not None and d in c.over_seg["ducked"] for c in cubes):
                    await d.send(type="duck", on=False)
        elif his and barge.get("unducked"):
            barge["unducked"] = False
            log.info("barge-in on %s: his words over it (%s), ducked while they are decided", self.cube.device,
                     " ".join(his))
            for d in barge["devices"]:
                if d.is_talking():
                    await d.send(type="duck", on=True)
