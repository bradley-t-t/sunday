"""The one spoken request for the owner's voice, and its answer."""

import asyncio
import time

import numpy as np

from constants.voices.VoiceConfig import ENROLL_ASK, log
from services.outputs.SpeechOutService import broadcast, new_qid, speech_log
from services.speakers import SpeakerIDService as speaker_id
from services.speakers.WhoseVoiceService import mode_changed
from services.voices.VoiceModelService import transcribe, voiceprint


class VoiceEnrollment:
    """Asks for the owner's voice and keeps the samples."""

    def __init__(self, cube):
        self.cube = cube

    async def enroll_capture(self, segment: np.ndarray, qid: str):
        """The answer to the one spoken request for voice samples: kept as samples, never
        answered as a question. Stretches unlike the rest (a TV underneath) are left out."""
        loop = asyncio.get_running_loop()
        try:
            heard = await loop.run_in_executor(None, transcribe, segment, False)
            kept = []
            for c in speaker_id.chunks(segment):
                emb, secs = await loop.run_in_executor(None, voiceprint.embed, c)
                if emb is not None:
                    kept.append((emb, secs))
            if len(kept) >= 3:
                e = np.stack([x for x, _ in kept])
                sims = e @ speaker_id._norm(e.mean(axis=0))
                kept = [k for k, s in zip(kept, sims) if s >= float(np.median(sims)) - 0.15]
            before = voiceprint.state.get("mode")
            for emb, secs in kept:
                voiceprint.add_sample(emb, {"device": self.cube.device, "seconds": round(secs, 2), "text": heard}, "enroll")
            mode_changed(before)
            total = sum(s for _, s in kept)
            log.info("voiceprint: enrollment on %s, %d stretch(es), %.1f s of speech: %s", self.cube.device, len(kept),
                     total, heard[:200])
            speech_log({"kind": "enroll", "at": time.time(), "qid": qid, "device": self.cube.device, "text": heard,
                        "samples": len(kept), "speech_s": round(total, 1), "voiceprint": voiceprint.status()})
            self.cube.archive(segment, {"qid": qid, "device": self.cube.device, "text": heard, "kind": "enrollment",
                                   "done": f"kept {len(kept)} stretch(es) as his"})
            line = ("Thanks, I have your voice now." if total >= 6 else
                    "Thanks. I'll learn the rest of your voice as we talk." if kept else
                    "I didn't catch that, so I'll learn your voice as we talk instead.")
            await self.cube.announcer.announce(line, new_qid(), "command")
        except Exception:
            log.exception("enrollment failed")
        finally:
            await self.cube.idle_if_done()

    async def ask_for_voice(self):
        """The one spoken request for a few sentences of the owner's voice."""
        qid = new_qid()
        broadcast(type="announce", id=qid, text=ENROLL_ASK)
        await self.cube.announcer.announce(ENROLL_ASK, qid, "enroll")
        self.cube.enroll_until = time.monotonic() + 90
        await self.cube.send(type="listen")   # the mic opens once it has finished saying it
