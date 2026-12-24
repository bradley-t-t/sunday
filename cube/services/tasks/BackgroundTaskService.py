"""Background tasks on the cube's event loop."""
import asyncio
import traceback

from services.audio.CubeAudioService import log

_tasks = set()


def spawn(coro):
    """A background task, kept until it ends, whose error is logged."""
    task = asyncio.ensure_future(coro)
    _tasks.add(task)
    task.add_done_callback(_task_ended)
    return task


def _task_ended(task):
    _tasks.discard(task)
    if task.cancelled():
        return
    e = task.exception()
    if e is not None:
        log("background task failed:\n" + "".join(traceback.format_exception(type(e), e, e.__traceback__)))
