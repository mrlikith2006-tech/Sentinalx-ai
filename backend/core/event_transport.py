"""Tenant-specific live fanout. Persistence and replay are handled by the event manager."""
import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol
from uuid import UUID

from redis.asyncio import Redis

from backend.contracts.security_events import Event


class SubscriptionClosed(Exception):
    pass


Receive = Callable[[], Awaitable[Event]]


class Transport(Protocol):
    async def send(self, event: Event) -> None: ...
    def listen(self, organization_id: UUID) -> AbstractAsyncContextManager[Receive]: ...


class MemoryTransport:
    def __init__(self, capacity: int = 64):
        if capacity < 1:
            raise ValueError("Queue capacity must be positive")
        self.capacity = capacity
        self._listeners: dict[UUID, set[asyncio.Queue]] = defaultdict(set)

    async def send(self, event: Event) -> None:
        for queue in tuple(self._listeners.get(event.organization_id, ())):
            if queue.full():
                self._listeners[event.organization_id].discard(queue)
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(event)

    @asynccontextmanager
    async def listen(self, organization_id: UUID) -> AsyncIterator[Receive]:
        queue = asyncio.Queue(self.capacity)
        listeners = self._listeners[organization_id]
        listeners.add(queue)

        async def receive() -> Event:
            event = await queue.get()
            if event is None:
                raise SubscriptionClosed()
            return event

        try:
            yield receive
        finally:
            listeners.discard(queue)
            if not listeners and self._listeners.get(organization_id) is listeners:
                self._listeners.pop(organization_id, None)


class RedisTransport:
    def __init__(self, redis: Redis):
        self.redis = redis

    @staticmethod
    def channel(org: UUID) -> str:
        return f"sentinel:events:v1:{org}"

    async def send(self, event: Event) -> None:
        await self.redis.publish(self.channel(event.organization_id), event.model_dump_json())

    @asynccontextmanager
    async def listen(self, organization_id: UUID) -> AsyncIterator[Receive]:
        async with self.redis.pubsub() as sub:
            await sub.subscribe(self.channel(organization_id))
            async with asyncio.timeout(3):
                while True:
                    ack = await sub.get_message(timeout=1)
                    if ack and ack["type"] == "subscribe":
                        break

            async def receive() -> Event:
                while True:
                    message = await sub.get_message(ignore_subscribe_messages=True, timeout=1)
                    if message and message["type"] == "message":
                        raw = message["data"]
                        if not isinstance(raw, (str, bytes)) or len(raw) > 4096:
                            continue
                        try:
                            return Event.from_wire(raw)
                        except ValueError:
                            continue
            yield receive
