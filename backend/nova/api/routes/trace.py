"""Authenticated live execution traces for the current backend process."""

import asyncio
import logging
from contextlib import suppress

import redis

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from nova.orchestration.trace import TraceManager
from nova.storage.redis import redis_enabled
from nova.api.ws_auth import POLICY_VIOLATION, authenticate_websocket

router = APIRouter()
logger = logging.getLogger(__name__)


@router.websocket("/api/ws/trace/{trace_id}")
async def trace_socket(websocket: WebSocket, trace_id: str):
    if len(trace_id) > 200:
        await websocket.close(code=POLICY_VIOLATION)
        return
    user = await authenticate_websocket(websocket)
    if user is None:
        return

    loop = asyncio.get_running_loop()
    queue = asyncio.Queue(maxsize=256)

    def enqueue(event):
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(event)

    def on_event(event):
        # Executor callbacks may run on worker threads; only touch the queue on its loop.
        loop.call_soon_threadsafe(enqueue, dict(event))

    # With Redis, events from every copy (this one included) come through it, once each. Subscribe before
    # accepting: the page starts the run as soon as the socket opens.
    pubsub = None
    if redis_enabled():
        try:
            pubsub = await TraceManager.subscribe(trace_id, user_id=user["_id"])
        except redis.RedisError:
            logger.warning("Live trace for %s: Redis is unavailable; showing this copy's events only", trace_id)
    subscription = [None if pubsub is not None else TraceManager.register(trace_id, on_event, user_id=user["_id"])]
    tasks = []
    try:
        await websocket.accept()

        async def send_events():
            while True:
                await websocket.send_json(await queue.get())

        async def wait_for_disconnect():
            while True:
                await websocket.receive_text()

        async def shared_events():
            await TraceManager.pump(pubsub, trace_id, enqueue)
            # Redis failed mid-run: keep showing what this copy emits.
            subscription[0] = TraceManager.register(trace_id, on_event, user_id=user["_id"])
            await asyncio.Event().wait()

        tasks = [asyncio.create_task(send_events()), asyncio.create_task(wait_for_disconnect())]
        if pubsub is not None:
            tasks.append(asyncio.create_task(shared_events()))
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError, WebSocketDisconnect):
                await task
        if pubsub is not None and not tasks:  # never pumped: close the subscription here
            with suppress(Exception):
                await pubsub.aclose()
        if subscription[0] is not None:
            TraceManager.unregister(trace_id, subscription[0], user_id=user["_id"])
