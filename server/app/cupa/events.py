"""Server-sent "something changed" hints.

An event carries only the game id and its sequence number; clients then fetch their own snapshot,
so nothing can leak through this channel and a lost event costs one polling interval. One watcher
per process reads the position from Postgres while someone listens, so a change made by another
worker (or due after a restart) is noticed as well.
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import FrameType

from .service import CupaService

logger = logging.getLogger(__name__)

_WATCH_SECONDS = 1.0
_HEARTBEAT_SECONDS = 15.0  # below the ~100 s idle limit of the Cloudflare proxy
_MAX_STREAM_SECONDS = 600.0  # then the browser reconnects, which re-checks the session


class GameEvents:
    def __init__(self, service: CupaService) -> None:
        self._service = service
        self._position: tuple[str, int] | None = None
        self._changed = asyncio.Condition()
        self._kick = asyncio.Event()
        self._listeners = 0
        self._watcher: asyncio.Task[None] | None = None
        self._closing = False

    def notify(self) -> None:
        """A mutation just committed in this process: look now instead of at the next tick."""
        self._kick.set()

    async def stream(self) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        ends_at = loop.time() + _MAX_STREAM_SECONDS
        self._listeners += 1
        if self._watcher is None or self._watcher.done():
            self._watcher = asyncio.create_task(self._watch())
        seen: tuple[str, int] | None = None
        try:
            yield "retry: 1000\n\n"
            while loop.time() < ends_at and not self._closing:
                try:
                    async with asyncio.timeout(_HEARTBEAT_SECONDS), self._changed:
                        last = seen
                        await self._changed.wait_for(
                            lambda last=last: self._closing or self._position != last
                        )
                        seen = self._position
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if seen is not None and not self._closing:
                    yield f"data: {json.dumps({'gameId': seen[0], 'seq': seen[1]})}\n\n"
        finally:
            self._listeners -= 1

    async def _watch(self) -> None:
        while self._listeners > 0:
            delay = _WATCH_SECONDS
            self._kick.clear()
            try:
                pulse = await self._service.pulse()
                if pulse is not None:
                    async with self._changed:
                        self._position = (str(pulse.game_id), pulse.seq)
                        self._changed.notify_all()
                    if pulse.next_due is not None:
                        until_due = (pulse.next_due - datetime.now(UTC)).total_seconds()
                        delay = min(delay, max(until_due, 0.02))
            except Exception:
                logger.exception("cupa: event watcher tick failed; clients keep polling")
            try:
                await asyncio.wait_for(self._kick.wait(), delay)
            except TimeoutError:
                pass

    def close_on_shutdown_signal(self) -> None:
        """End the open streams as soon as the process is told to stop.

        Uvicorn waits for open connections *before* the lifespan teardown, so an open quiz tab would
        otherwise hold Braindan's own cleanup until Docker kills the container. Its handler still
        runs; this one only goes first.
        """
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGTERM, signal.SIGINT):
            previous = signal.getsignal(signum)
            if not callable(previous):
                continue

            def handle(number: int, frame: FrameType | None, previous=previous) -> None:
                loop.call_soon_threadsafe(lambda: loop.create_task(self.close()))
                previous(number, frame)

            signal.signal(signum, handle)

    async def close(self) -> None:
        self._closing = True
        async with self._changed:
            self._changed.notify_all()

    async def stop(self) -> None:
        if self._watcher is not None:
            self._watcher.cancel()
            await asyncio.gather(self._watcher, return_exceptions=True)
            self._watcher = None
