import asyncio
from contextlib import contextmanager
from typing import Iterator
from uuid import UUID


class DashboardEvents:
    """Single-process feed of minimized decision identifiers."""

    def __init__(self) -> None:
        self.listeners: set[asyncio.Queue[UUID | None]] = set()

    @contextmanager
    def subscribe(self) -> Iterator[asyncio.Queue[UUID | None]]:
        queue: asyncio.Queue[UUID | None] = asyncio.Queue(maxsize=32)
        self.listeners.add(queue)
        try:
            yield queue
        finally:
            self.listeners.discard(queue)

    def publish(self, value: UUID | None) -> None:
        for queue in self.listeners:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(value)
