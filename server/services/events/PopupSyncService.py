"""What every popup is kept in step with: the work, the devices and the chats."""

import asyncio

from constants.profiles import OwnerConfig as owner_config
from constants.voices.VoiceConfig import log, spawn
from services.devices.CubeRegistryService import cubes, sounding, viewers
from services.events.TaskService import alive, task
from services.jobs import VoiceJobService as voice_jobs
from services.outputs.SpeechOutService import active, broadcast
from services.phones.PhoneAnswerService import phone_live
from services.startups.OptionalPartService import chats
from utils.environments.EnvironmentUtility import env_float


def devices_now() -> dict:
    return {"cubes": sorted({c.device for c in cubes if not c.ear}), "ears": sorted({c.device for c in cubes if c.ear}),
            "hw_muted": sorted({c.device for c in cubes if c.hw_muted})}


def live_ids() -> list:
    """Everything still in progress: an open mic, a question being worked on, an announcement."""
    ids = set()
    for c in cubes:
        if c.vad is not None and getattr(c, "qid", None):
            ids.add(c.qid)
        for t in list(c.turns) + list(c.announcing):
            if getattr(t, "qid", None):
                ids.add(t.qid)
    return sorted(ids | phone_live)


def snapshot() -> dict:
    return {"active": list(active.values()), "live": live_ids(), "playing": sorted(sounding), "devices": devices_now(),
            "chats": chat_list.rows if chat_list else []}


chat_list = None


def chats_changed(rows):
    broadcast(type="chats", chats=rows)


def start_chats():
    """Every Claude chat on the Pi, the Mac and the PC, kept fresh and sent to the popups."""
    global chat_list
    try:
        chat_list = chats.Chats(chats.hosts_from_config(owner_config),
                                jobs=lambda: voice_jobs.job_runner.status() if voice_jobs.job_runner else [],
                                on_change=chats_changed, log=log)
    except Exception:
        log.exception("the chat list could not start")
        chat_list = None
        return
    spawn(chat_list.keep())


SYNC_EVERY = env_float("VOICE_SYNC_EVERY", 10)


async def keep_in_sync():
    """Drop items whose reporter died without saying so, and send every popup the
    truth, so nothing it draws can outlive the work behind it."""
    while True:
        await asyncio.sleep(SYNC_EVERY)
        for k, e in list(active.items()):
            if e.get("pid") and not alive(e["pid"]):
                log.info("dropping %s: its process %d is gone", k, e["pid"])
                task("end", k)
        if viewers:
            broadcast(type="sync", **snapshot())
