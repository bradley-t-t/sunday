"""The ear's log, and its background tasks, whose errors go to it."""
import asyncio
import time
import traceback


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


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
