"""The sessions behind /ask and the parts of a split request."""

import asyncio

from constants.voices.VoiceConfig import spawn, THREADS
from services.claude_sessions.VoiceSessionService import Claude, pool
from utils.environments.EnvironmentUtility import env_int


async def his_sessions(n: int) -> list:
    """(session, from /ask's pool) for each part: free voice sessions, then idle /ask ones, then busy
    voice ones, since waiting a turn beats a cold start."""
    free = [c for c in pool if not c.lock.locked()]
    warm = [s for s in ask_pool if s not in asking and s.proc is not None and s.proc.returncode is None]
    busy = [c for c in pool if c.lock.locked()]
    out = [(c, False) for c in free[:n]]
    for s in warm[:n - len(out)]:
        hold(s)
        s.ask_uses += 1
        out.append((s, True))
    while len(out) < n:
        out.append(((busy or pool)[len(out) % len(busy or pool)], False))
    return out


async def ask_sessions(n: int) -> list:
    """Sessions for the parts of a typed request: /ask's own, as a timed question gets."""
    tasks = [asyncio.ensure_future(ask_session()) for _ in range(n)]
    try:
        return [(s, True) for s in await asyncio.gather(*tasks)]
    except BaseException:
        # A callback, not an await: a second cancel can't skip it, and it covers one still starting.
        for t in tasks:
            t.add_done_callback(_let_go_unused)
        raise


def _let_go_unused(t: asyncio.Task):
    if not t.cancelled() and t.exception() is None:
        let_go(t.result())


ask_pool: list = []      # /ask's own warm sessions, out of the voice pool: their conversations are never the speaker's
asking: dict = {}        # session -> how many questions it is answering now
ASK_POOL = env_int("VOICE_ASK_POOL", THREADS)   # as many as questions that can be worked on at once
ASK_USES = 6             # a session is swapped for a fresh one after this many questions


def hold(s):
    asking[s] = asking.get(s, 0) + 1


def let_go(s):
    """One question on `s` is over; it is idle once none is left."""
    left = asking.get(s, 0) - 1
    if left > 0:
        asking[s] = left
    else:
        asking.pop(s, None)


async def new_ask_session() -> "Claude":
    s = Claude()
    s.folds, s.ask_uses = False, 0
    await s.start()
    ask_pool.append(s)
    return s


async def ask_session() -> "Claude":
    """A warm session for /ask, so timing excludes a cold start. The caller calls let_go(session)
    when done; after ASK_USES questions it is replaced by one started ahead."""
    for s in [s for s in ask_pool if s not in asking and
              (s.ask_uses >= ASK_USES or (s.proc is not None and s.proc.returncode is not None))]:
        ask_pool.remove(s)
        if s.proc and s.proc.returncode is None:
            s.proc.kill()
    idle = [s for s in ask_pool if s not in asking]
    if idle:
        s = idle[0]
    elif len(ask_pool) < ASK_POOL + 1:
        s = await new_ask_session()
    else:
        s = min(ask_pool, key=lambda x: x.ask_uses)
    hold(s)
    s.ask_uses += 1
    if s.ask_uses == ASK_USES - 1 and len(ask_pool) <= ASK_POOL:
        spawn(new_ask_session())
    try:
        if not s.lock.locked():      # one that is busy is started by ask(), under the same lock
            async with s.lock:
                await s.ensure()
    except BaseException:
        let_go(s)
        raise
    return s
