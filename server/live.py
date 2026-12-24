"""Tells open screens when their queue changed.

Each server process keeps one connection that LISTENs, so it doesn't matter which process
handled the request that changed something.
"""

import asyncio
import logging
from collections import defaultdict
from contextlib import contextmanager

import asyncpg

log = logging.getLogger("uvicorn.error")

# A connection can die without either side being told. Asking now and then finds out, and keeps
# databases that pause when idle awake for as long as this server runs.
CHECK_SECONDS = 60


class Live:
    def __init__(self, dsn):
        self._dsn = dsn
        self._screens = defaultdict(set)
        self._task = None
        self._listening = asyncio.Event()

    async def start(self):
        self._task = asyncio.create_task(self._listen())
        await asyncio.wait_for(self._listening.wait(), 15)

    async def stop(self):
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)

    @contextmanager
    def watch(self, queue_id):
        """An event that is set whenever the queue changes. Several changes in a row set it once."""
        changed = asyncio.Event()
        self._screens[queue_id].add(changed)
        try:
            yield changed
        finally:
            self._screens[queue_id].discard(changed)
            if not self._screens[queue_id]:
                del self._screens[queue_id]

    def _heard(self, _connection, _pid, _channel, payload):
        for changed in self._screens.get(int(payload), ()):
            changed.set()

    async def _listen(self):
        delay = 0.5
        while True:
            connection = None
            try:
                connection = await asyncpg.connect(self._dsn, timeout=10)
                lost = asyncio.Event()
                connection.add_termination_listener(lambda _: lost.set())
                await connection.add_listener("queue_changed", self._heard)
                # Anything that changed while nobody was listening was missed, so every screen looks again.
                for screens in list(self._screens.values()):
                    for changed in screens:
                        changed.set()
                self._listening.set()
                delay = 0.5
                while not lost.is_set():
                    try:
                        await asyncio.wait_for(lost.wait(), CHECK_SECONDS)
                    except TimeoutError:
                        await connection.execute("SELECT 1", timeout=10)
                log.warning("Lost the connection that listens for changes")
            except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError, asyncio.TimeoutError) as error:
                log.warning("Can't listen for changes: %r", error)
            finally:
                if connection and not connection.is_closed():
                    connection.terminate()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 15)
