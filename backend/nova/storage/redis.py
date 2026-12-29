"""Shared Redis clients for running Nova as several copies.

Everything that uses Redis checks redis_enabled() first: with no REDIS_URL, Nova keeps its in-process
behaviour. Clients retry connection errors with backoff, so they recover by themselves when Redis
comes back.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

import redis
import redis.asyncio as redis_async
from redis.backoff import NoBackoff
from redis.client import Pipeline
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry

from nova.settings import settings

logger = logging.getLogger(__name__)

# Names this backend process in what it publishes, so other copies can tell whose event it was.
COPY_ID = uuid.uuid4().hex[:12]
_lock = threading.Lock()
_sync: dict[str, redis.Redis] = {}
_async: dict[tuple[str, int], redis_async.Redis] = {}
_RETRY_ON = (RedisConnectionError, RedisTimeoutError)


def redis_url() -> str:
    return (getattr(settings, "REDIS_URL", "") or "").strip()


def redis_enabled() -> bool:
    return bool(redis_url())


# Most callers run on the event loop, so a Redis that is down must cost little: short timeouts, no retries,
# and after a connection failure the client fails at once for a cool-down instead of waiting again.
FAILURE_COOLDOWN_SECONDS = 5.0


def _options() -> dict:
    return {"decode_responses": True, "health_check_interval": 15, "socket_connect_timeout": 1,
            "socket_timeout": 2, "socket_keepalive": True}


class Breaker:
    """After a connection failure, fail fast for FAILURE_COOLDOWN_SECONDS, then let one call try again."""

    def __init__(self) -> None:
        self._until = float("-inf")
        self._down = False
        self._mu = threading.Lock()

    def suspended(self) -> bool:
        return time.monotonic() < self._until

    def trip(self, exc: BaseException) -> None:
        with self._mu:
            self._until = time.monotonic() + FAILURE_COOLDOWN_SECONDS
            first, self._down = not self._down, True
        if first:
            logger.warning("Redis is unavailable (%s); failing fast, retrying every %.0f s", exc,
                           FAILURE_COOLDOWN_SECONDS)

    def ok(self) -> None:
        if self._down or self._until != float("-inf"):
            with self._mu:
                was_down, self._down, self._until = self._down, False, float("-inf")
            if was_down:
                logger.info("Redis is reachable again")

    def check(self) -> None:
        if self.suspended():
            raise RedisConnectionError("Redis is unavailable (cooling down)")


class _GuardedPipeline(Pipeline):
    def execute(self, raise_on_error: bool = True):
        breaker = self._nova_breaker
        breaker.check()
        try:
            result = super().execute(raise_on_error)
        except _RETRY_ON as exc:
            breaker.trip(exc)
            raise
        breaker.ok()
        return result


class GuardedRedis(redis.Redis):
    """A sync client whose every command (scripts and pipelines included) goes through one Breaker."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.breaker = Breaker()

    def execute_command(self, *args, **options):
        self.breaker.check()
        try:
            result = super().execute_command(*args, **options)
        except _RETRY_ON as exc:
            self.breaker.trip(exc)
            raise
        self.breaker.ok()
        return result

    def pipeline(self, transaction: bool = True, shard_hint=None) -> Pipeline:
        pipe = _GuardedPipeline(self.connection_pool, self.response_callbacks, transaction, shard_hint)
        pipe._nova_breaker = self.breaker
        return pipe


def make_client(url: str) -> GuardedRedis:
    return GuardedRedis.from_url(url, retry=Retry(NoBackoff(), 0), **_options())


def get_redis() -> GuardedRedis:
    url = redis_url()
    with _lock:
        client = _sync.get(url)
        if client is None:
            client = make_client(url)
            _sync[url] = client
        return client


def get_async_redis() -> redis_async.Redis:
    """One client per event loop (asyncio connections can't cross loops)."""
    from redis.asyncio.retry import Retry as AsyncRetry

    url = redis_url()
    key = (url, id(asyncio.get_running_loop()))
    with _lock:
        client = _async.get(key)
        if client is None:
            client = redis_async.Redis.from_url(url, retry=AsyncRetry(NoBackoff(), 0), **_options())
            _async[key] = client
        return client


def redis_available() -> bool:
    """PING with a 1 s timeout. Never raises."""
    if not redis_enabled():
        return False
    breaker = get_redis().breaker
    if breaker.suspended():
        return False
    try:
        probe = redis.Redis.from_url(redis_url(), socket_connect_timeout=1, socket_timeout=1,
                                     retry=Retry(NoBackoff(), 0))
        try:
            up = bool(probe.ping())
        finally:
            probe.close()
    except Exception as exc:  # noqa: BLE001 - any failure means "not available"
        breaker.trip(exc)
        return False
    breaker.ok()
    return up


def reset_clients() -> None:
    """Forget cached clients (tests, or after REDIS_URL changes)."""
    with _lock:
        for client in _sync.values():
            client.close()
        _sync.clear()
        _async.clear()


_RELEASE = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0"


@asynccontextmanager
async def startup_lock(*, name: str = "nova:startup", url: str | None = None, ttl_ms: int = 300_000,
                       wait_seconds: float = 300.0, poll_seconds: float = 1.0) -> AsyncIterator[None]:
    """Let one backend copy at a time run start-up jobs (indexes, migrations, seeding).

    Without Redis it does nothing. A copy that waits longer than wait_seconds goes ahead anyway (the jobs
    are safe to repeat); the lock expires on its own after ttl_ms if its holder dies.
    """
    if not url and not redis_enabled():
        yield
        return
    client = redis_async.Redis.from_url(url, decode_responses=True) if url else get_async_redis()
    token = f"{COPY_ID}:{uuid.uuid4().hex[:8]}"
    held = False
    deadline = time.monotonic() + wait_seconds
    try:
        while True:
            try:
                held = bool(await client.set(name, token, nx=True, px=ttl_ms))
            except redis.RedisError:
                logger.warning("Start-up lock unavailable (Redis); running start-up jobs without it")
                break
            if held:
                break
            if time.monotonic() >= deadline:
                logger.warning("Waited %.0f s for another copy's start-up jobs; going ahead", wait_seconds)
                break
            await asyncio.sleep(poll_seconds)
        yield
    finally:
        if held:
            try:
                await client.eval(_RELEASE, 1, name, token)
            except redis.RedisError:
                logger.warning("Couldn't release the start-up lock; it expires on its own")
        if url:
            await client.aclose()
