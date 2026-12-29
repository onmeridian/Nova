"""Cancellation registry for in-flight agent runs.

Handles live in this process. With REDIS_URL set, every copy also records its runs in Redis
({PREFIX}run:{user}:{trace}), a Stop on any copy sets {PREFIX}cancel:{user}:{trace} and is broadcast on
{PREFIX}cancel, and each copy's listener (started in the app lifespan) sets the matching local events.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from dataclasses import dataclass, field
from threading import RLock

import redis

from nova.storage import redis as nova_redis

logger = logging.getLogger(__name__)
PREFIX = "nova:"
RUN_TTL_SECONDS = 6 * 3600
CANCEL_TTL_SECONDS = 3600
SEP = "\x1f"


def _run_key(user_id: str, trace_id: str) -> str:
    return f"{PREFIX}run:{user_id}:{trace_id}"


def _cancel_key(user_id: str, trace_id: str) -> str:
    return f"{PREFIX}cancel:{user_id}:{trace_id}"


def _shared(action) -> object:
    """Run action(client) when Redis is on; Redis trouble is logged and ignored (local behaviour stays)."""
    if not nova_redis.redis_enabled():
        return None
    try:
        return action(nova_redis.get_redis())
    except redis.RedisError:
        logger.warning("Run cancellation couldn't reach Redis", exc_info=True)
        return None


@dataclass(eq=False)
class RunCancelHandle:
    """Unique cancellation handle for a single in-flight run."""

    user_id: str
    trace_id: str
    event: asyncio.Event = field(default_factory=asyncio.Event)

    def is_cancelled(self) -> bool:
        return self.event.is_set()


class RunCancellationRegistry:
    """Tracks active agent runs by (user_id, trace_id) with per-run handles."""

    _lock = RLock()
    _handles: dict[tuple[str, str], list[RunCancelHandle]] = {}
    _listener: asyncio.Task | None = None

    @classmethod
    def register(cls, trace_id: str, *, user_id: str = "") -> RunCancelHandle:
        handle = RunCancelHandle(user_id=user_id or "", trace_id=trace_id or "")
        if not trace_id:
            return handle
        key = (handle.user_id, handle.trace_id)
        with cls._lock:
            cls._handles.setdefault(key, []).append(handle)

        def record(client):  # a new run starts uncancelled, even if an old Stop for this id is still kept
            pipe = client.pipeline()
            pipe.delete(_cancel_key(*key))
            pipe.set(_run_key(*key), nova_redis.COPY_ID, ex=RUN_TTL_SECONDS)
            pipe.execute()

        _shared(record)
        return handle

    @classmethod
    def cancel(cls, trace_id: str, *, user_id: str = "") -> bool:
        if not trace_id:
            return False
        key = (user_id or "", trace_id)
        with cls._lock:
            handles = list(cls._handles.get(key) or ())
            for handle in handles:
                handle.event.set()

        def broadcast(client) -> bool:
            if not handles and not client.exists(_run_key(*key)):
                return False  # no copy is running it: nothing to stop, and no Stop kept for a later run
            pipe = client.pipeline()
            pipe.set(_cancel_key(*key), "1", ex=CANCEL_TTL_SECONDS)
            pipe.publish(f"{PREFIX}cancel", f"{key[0]}{SEP}{key[1]}")
            pipe.execute()
            return True

        return bool(handles) or bool(_shared(broadcast))

    @classmethod
    def is_cancelled(cls, trace_id: str, *, user_id: str = "") -> bool:
        if not trace_id:
            return False
        key = (user_id or "", trace_id)
        with cls._lock:
            handles = cls._handles.get(key) or ()
            if any(h.event.is_set() for h in handles):
                return True
        return bool(_shared(lambda client: client.exists(_cancel_key(*key))))

    @classmethod
    def unregister(cls, handle: RunCancelHandle | str, *, user_id: str = "") -> None:
        if isinstance(handle, str):
            if not handle:
                return
            key = (user_id or "", handle)
            with cls._lock:
                cls._handles.pop(key, None)
            _shared(lambda client: client.delete(_run_key(*key)))
            return

        if not handle.trace_id:
            return
        key = (handle.user_id, handle.trace_id)
        with cls._lock:
            bucket = cls._handles.get(key)
            if not bucket:
                return
            cls._handles[key] = [h for h in bucket if h is not handle]
            if cls._handles[key]:
                return
            cls._handles.pop(key, None)
        _shared(lambda client: client.delete(_run_key(*key)))

    @classmethod
    def _set_local(cls, user_id: str, trace_id: str) -> None:
        with cls._lock:
            for handle in cls._handles.get((user_id, trace_id)) or ():
                handle.event.set()

    @classmethod
    async def _listen(cls) -> None:
        channel = f"{PREFIX}cancel"
        failing = False
        while True:
            pubsub = nova_redis.get_async_redis().pubsub()
            try:
                await pubsub.subscribe(channel)
                if failing:
                    logger.info("Run cancellation listener reconnected to Redis")
                    failing = False
                while True:
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if message is not None:
                        user_id, _, trace_id = str(message["data"]).partition(SEP)
                        cls._set_local(user_id, trace_id)
            except redis.RedisError as exc:
                if not failing:  # once per outage, not every second
                    logger.warning("Run cancellation listener lost Redis (%s); retrying every second", exc)
                failing = True
            finally:
                await asyncio.shield(pubsub.aclose())
            await asyncio.sleep(1.0)

    @classmethod
    async def start_cancel_listener(cls) -> None:
        """One per copy, with REDIS_URL set: a Stop sent to any copy reaches runs on this one."""
        if not nova_redis.redis_enabled() or (cls._listener is not None and not cls._listener.done()):
            return
        cls._listener = asyncio.get_running_loop().create_task(cls._listen())

    @classmethod
    async def stop_cancel_listener(cls) -> None:
        task, cls._listener = cls._listener, None
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
