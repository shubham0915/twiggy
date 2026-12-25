"""In-process order notifications. This is why the server runs a single worker."""

import asyncio
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager


class OrderHub:
    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Event]] = defaultdict(set)
        # Set when an order was placed or cancelled, so the simulator re-plans its sleep.
        self.schedule_changed = asyncio.Event()

    def order_changed(self, order_id: str) -> None:
        """Tell the simulator and any live trackers. Call after the commit."""
        self.schedule_changed.set()
        self.publish(order_id)

    def publish(self, order_id: str) -> None:
        for event in self._subscribers.get(order_id, ()):
            event.set()

    @contextmanager
    def subscribe(self, order_id: str) -> Iterator[asyncio.Event]:
        event = asyncio.Event()
        self._subscribers[order_id].add(event)
        try:
            yield event
        finally:
            self._subscribers[order_id].discard(event)
            if not self._subscribers[order_id]:
                del self._subscribers[order_id]
