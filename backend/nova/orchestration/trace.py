import asyncio
import json
import logging
from threading import RLock

import redis

from nova.observability.logger import user_id_ctx
from nova.storage import redis as nova_redis

logger = logging.getLogger(__name__)
PREFIX = "nova:"  # with REDIS_URL set, events also go out on {PREFIX}trace:{user}:{trace} for every copy


def _channel(user_id: str, trace_id: str) -> str:
    return f"{PREFIX}trace:{user_id}:{trace_id}"


class TraceManager:
    """User-scoped subscriptions for execution events: local callbacks, and Redis pub/sub across copies."""
    _listeners = {}
    _lock = RLock()

    @classmethod
    def register(cls, trace_id: str, callback, *, user_id: str):
        key = (str(user_id), trace_id)
        subscription = object()
        with cls._lock:
            cls._listeners.setdefault(key, {})[subscription] = callback
        return subscription

    @classmethod
    def unregister(cls, trace_id: str, subscription, *, user_id: str):
        key = (str(user_id), trace_id)
        with cls._lock:
            listeners = cls._listeners.get(key)
            if listeners is not None:
                listeners.pop(subscription, None)
                if not listeners:
                    cls._listeners.pop(key, None)

    @classmethod
    def emit(cls, trace_id: str, data: dict):
        with cls._lock:
            callbacks = tuple(cls._listeners.get((str(user_id_ctx.get()), trace_id), {}).values())
        for callback in callbacks:
            try:
                callback(data)
            except Exception:
                pass
        if nova_redis.redis_enabled():
            try:
                body = json.dumps({"copy": nova_redis.COPY_ID, "event": data}, default=str)
                nova_redis.get_redis().publish(_channel(str(user_id_ctx.get()), trace_id), body)
            except (redis.RedisError, TypeError, ValueError):
                logger.debug("Couldn't share trace event for %s", trace_id, exc_info=True)

    @classmethod
    async def subscribe(cls, trace_id: str, *, user_id: str):
        """With REDIS_URL set: subscribe to this user's events for trace_id (from every copy, this one
        included). Await it before telling the browser the socket is open, so a run started then loses
        nothing. Raises redis.RedisError when Redis is down."""
        pubsub = nova_redis.get_async_redis().pubsub()
        try:
            await pubsub.subscribe(_channel(str(user_id), trace_id))
        except BaseException:
            await asyncio.shield(pubsub.aclose())
            raise
        return pubsub

    @classmethod
    async def pump(cls, pubsub, trace_id: str, callback) -> None:
        """Deliver what a subscribe() receives until cancelled or Redis fails; closes the subscription."""
        try:
            while True:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if message is None:
                    continue
                try:
                    event = json.loads(message["data"])["event"]
                except (TypeError, ValueError, KeyError):
                    continue
                callback(event)
        except redis.RedisError:
            logger.warning("Live trace for %s: Redis is unavailable; showing this copy's events only", trace_id)
        finally:
            await asyncio.shield(pubsub.aclose())

    @classmethod
    async def listen(cls, trace_id: str, callback, *, user_id: str) -> None:
        """subscribe() then pump(): this user's events for trace_id from every copy, until cancelled."""
        try:
            pubsub = await cls.subscribe(trace_id, user_id=user_id)
        except redis.RedisError:
            logger.warning("Live trace for %s stopped: Redis is unavailable", trace_id)
            return
        await cls.pump(pubsub, trace_id, callback)
